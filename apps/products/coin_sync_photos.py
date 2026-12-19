"""Authenticated photo batches, independent of the specimen field checkpoint."""
import base64
import hashlib
import re
import time
from io import BytesIO
from uuid import UUID, uuid4

from django.core import signing
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.management import CommandError
from django.db import transaction
from PIL import Image, ImageOps

from .coin_backup import require, write_archive
from .coin_collection import clean_specimen_photo, MAX_PHOTO_BYTES
from .management.commands.export_coin_collection import issue_snapshot
from .management.commands.prepare_coin_uuids import digest
from .management.commands.preview_coin_sync import signature
from .models import CoinSpecimen, CoinSpecimenPhoto

CHUNK = 1024 * 1024
BATCH = 10
SALT = "mooneta.photo.276"
STALE = "Фотографии или выпуск изменились. Повторите сверку фото."


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(raw):
    return base64.b64encode(raw).decode("ascii")


def validate_image(raw):
    try:
        return clean_specimen_photo(ContentFile(raw))[1]
    except ValidationError as exc:
        raise CommandError("Файл фотографии повреждён или имеет недопустимый формат.") from exc


def index(user):
    result = {}
    coins = CoinSpecimen.objects.filter(owner=user).select_related(
        "issue__coin_type__denomination__currency_system__period__country")
    for coin in coins:
        require(coin.sync_uuid, "Не у всех экземпляров есть UUID. Проверьте шаг 267.")
        issue = issue_snapshot(coin.issue)
        result[str(coin.sync_uuid)] = dict(issue=digest(signature(issue)), number=coin.pk, photos={},
            title=" · ".join(str(issue[k]) for k in ("issuer", "title", "year") if issue[k]))
    photos = CoinSpecimenPhoto.objects.filter(specimen__owner=user)
    for pk, uid, side in photos.values_list("pk", "specimen__sync_uuid", "side"):
        entry = result.get(str(uid))
        require(entry is not None, STALE)
        raw = photos.filter(pk=pk).values_list("image", flat=True).first()
        require(raw is not None, STALE)
        entry["photos"][side] = sha(raw)
    return result


def current(user, item, lock=False):
    require(item["side"] in CoinSpecimenPhoto.Side.values, "Неизвестная сторона.")
    qs = CoinSpecimen.objects.filter(owner=user, sync_uuid=UUID(item["uid"]))
    coin = (qs.select_for_update() if lock else qs).first()
    require(coin and digest(signature(issue_snapshot(coin.issue))) == item["issue"], STALE)
    photos = coin.photos.filter(side=item["side"])
    photo = (photos.select_for_update() if lock else photos).first()
    return coin, bytes(photo.image) if photo else None


def source(user, item, thumb=False):
    _, raw = current(user, item)
    require(raw and sha(raw) == item["new"], STALE)
    validate_image(raw)
    if not thumb:
        return raw
    with Image.open(BytesIO(raw)) as image:
        image.thumbnail((360, 280))
        output = BytesIO()
        ImageOps.exif_transpose(image).convert("RGB").save(output, "JPEG", quality=83)
        return output.getvalue()


def check(user, items, lock=False):
    require(isinstance(items, list) and 0 < len(items) <= BATCH, "Неверный размер пакета фото.")
    seen = set()
    changes = []
    for item in items:
        require(re.fullmatch("[a-f0-9]{64}", item["new"]), "Неверный SHA-256.")
        coin, raw = current(user, item, lock)
        slot = (coin.pk, item["side"])
        require(slot not in seen, "Повтор стороны.")
        seen.add(slot)
        actual = sha(raw) if raw is not None else None
        if actual == item["new"]:
            continue
        require(actual == item["old"], STALE)
        changes.append((coin, item))
    return changes


def apply(user, home, items, read):
    # Check every file before changing any photo in this destination batch.
    types = {}
    for _, item in check(user, items):
        raw = read(item)
        require(sha(raw) == item["new"], "Контрольная сумма файла не совпала.")
        types[item["new"]] = validate_image(raw)
    with transaction.atomic():
        changes = check(user, items, True)
        if not changes:
            return dict(count=0, backup=None)
        backups = home / "backups"
        backups.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = backups / f"before-photos-{uuid4()}.zip"
        write_archive(path, user)
        for coin, item in changes:
            raw = read(item)
            require(sha(raw) == item["new"] and item["new"] in types, STALE)
            coin.photos.update_or_create(side=item["side"], defaults={
                "image": raw, "content_type": types[item["new"]]})
        require(not check(user, items, True), STALE)
        return dict(count=len(changes), backup=path.name)


def api(user, home, data, auth_hash):
    require(data["username"] == user.get_username(), "Другой владелец коллекции.")
    action = data["action"]
    if action == "photo_index":
        return dict(coins=index(user))
    if action == "photo_get":
        return dict(image=encode(source(user, data["item"], data["thumb"])))
    items = data["items"]
    binding = [user.pk, auth_hash, digest(items)]
    if action == "photo_check":
        changes = check(user, items)
        return dict(ticket=signing.dumps(binding, salt=SALT),
                    needed=[item["new"] for _, item in changes])
    require(action in ("photo_part", "photo_commit"), "Неизвестная операция фото.")
    require(signing.loads(data["ticket"], salt=SALT, max_age=600) == binding, STALE)
    folder = home / "photo-parts"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    prefix = digest(binding)

    def part(code, number):
        return folder / f"{prefix}-{code}-{number}.part"

    if action == "photo_part":
        code, number = data["sha"], data["number"]
        require(code in [i["new"] for i in items] and type(number) is int
                and 0 <= number < MAX_PHOTO_BYTES // CHUNK, STALE)
        raw = base64.b64decode(data["chunk"], validate=True)
        require(0 < len(raw) <= CHUNK, "Неверный размер блока.")
        if number == 0:
            for path in folder.glob("*.part"):
                if path.exists() and path.stat().st_mtime < time.time() - 1800:
                    path.unlink(missing_ok=True)
        require(sha(raw) == data["checksum"], "Ошибка передачи блока.")
        part(code, number).write_bytes(raw)
        return dict(received=number)

    def read(item):
        size = item["size"]
        require(type(size) is int and 0 < size <= MAX_PHOTO_BYTES, STALE)
        return b"".join(part(item["new"], n).read_bytes() for n in range((size+CHUNK-1)//CHUNK))

    try:
        return apply(user, home, items, read)
    finally:
        for path in folder.glob(prefix + "-*.part"):
            path.unlink(missing_ok=True)

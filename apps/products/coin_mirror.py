"""One-way replacement of the portable portion of an owner's collection."""

import base64
import re
import time
from uuid import UUID, uuid4

from django.contrib.auth import get_user_model
from django.core import signing
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.utils import timezone

from . import coin_sync_helpers as helpers, coin_sync_photos as images, coin_sync_wishes as wishes
from .coin_backup import require, links, write_archive
from .coin_rollback import plain
from .coin_sync_api import snapshot
from .management.commands.export_coin_collection import SPECIMEN_FIELDS
from .management.commands.prepare_coin_uuids import digest
from .models import CoinSpecimen, CoinSpecimenExchange, CoinIssueWish, CoinSpecimenPhoto
from .models.coin_helper import CoinQuestion

STALE = "Состояние изменилось. Запустите новую сверку. Повторно замену не запускайте без проверки."
SALT = "mooneta.mirror.462"
TTL = 1800
FIELDS = set(SPECIMEN_FIELDS) - {"created_at", "updated_at"}
SIDES = {"local": "ПК", "server": "Beget"}


def state(user):
    coins = {}
    photos = images.index(user)
    for row in plain(snapshot(user))["specimens"]:
        uid = row["sync_uuid"]
        require(uid and uid in photos and uid not in coins, STALE)
        coins[uid] = dict(
            issue=row["issue"], values={k: row["values"][k] for k in FIELDS}, photos=photos[uid]["photos"]
        )
    wanted = wishes.index(user)
    require(all(len(x["ids"]) == 1 for x in wanted.values()), "Есть неоднозначные отметки «Хочу».")
    trades = CoinSpecimenExchange.objects.filter(owner=user).values_list(
        "given__sync_uuid", "received__sync_uuid"
    )
    return dict(
        coins=coins,
        wishes={k: dict(issue=v["issue"], priority=v.get("priority", 0)) for k, v in wanted.items()},
        helpers=helpers.index(user),
        trades={str(a): str(b) for a, b in trades},
    )


def slots(value):
    return {(uid, side): code for uid, c in value["coins"].items() for side, code in c["photos"].items()}


def diff(old, new):
    a, b = slots(old), slots(new)
    files = [
        dict(uid=u, side=s, new=h, issue=wishes.identity(new["coins"][u]["issue"]))
        for (u, s), h in b.items()
        if a.get((u, s)) != h
    ]
    summary = []
    for title, x, y in [
        (
            "Экземпляры",
            {k: (v["issue"], v["values"]) for k, v in old["coins"].items()},
            {k: (v["issue"], v["values"]) for k, v in new["coins"].items()},
        ),
        ("Фото", a, b),
        ("Хочу купить", old["wishes"], new["wishes"]),
        ("Помощники и заявки", old["helpers"]["values"], new["helpers"]["values"]),
        ("Обмены", old["trades"], new["trades"]),
    ]:
        summary.append(
            (
                title,
                len(x),
                len(y),
                len(y.keys() - x.keys()),
                sum(x[k] != y[k] for k in x.keys() & y.keys()),
                len(x.keys() - y.keys()),
            )
        )
    return summary, files


@transaction.atomic
def validate(user, old, new):
    require(set(new) == {"coins", "wishes", "helpers", "trades"}, STALE)
    coins = new["coins"]
    require(
        isinstance(coins, dict) and isinstance(new["wishes"], dict) and isinstance(new["trades"], dict),
        STALE,
    )
    catalog = {}
    for uid, c in coins.items():
        require(str(UUID(uid)) == uid and set(c["values"]) == FIELDS, STALE)
        require(
            set(c["photos"]) <= set(CoinSpecimenPhoto.Side.values)
            and all(re.fullmatch("[a-f0-9]{64}", s) for s in c["photos"].values()),
            STALE,
        )
        if uid in old["coins"]:
            require(
                old["coins"][uid]["issue"] == c["issue"],
                "Один UUID связан с разными выпусками. Замена остановлена.",
            )
        catalog[wishes.identity(c["issue"])] = c["issue"]
    for k, item in new["wishes"].items():
        require(
            k == wishes.identity(item["issue"]) and item["priority"] in CoinIssueWish.Priority.values,
            STALE,
        )
        catalog[k] = item["issue"]
    ids = wishes.matches(list(catalog.values()))
    require(
        ids.keys() == catalog.keys(),
        "В целевом каталоге отсутствует выпуск или найден дубль. Сначала выровняйте каталоги.",
    )
    for uid, c in coins.items():
        if old["coins"].get(uid, {}).get("values") != c["values"]:
            specimen = CoinSpecimen(
                owner=user, issue_id=ids[wishes.identity(c["issue"])], sync_uuid=uid, **c["values"]
            )
            specimen.full_clean(
                exclude=["owner", "issue"], validate_unique=False, validate_constraints=False
            )
    for given, received in new["trades"].items():
        require(
            given in coins
            and received in coins
            and given != received
            and coins[given]["values"]["exchanged_on"],
            STALE,
        )
    require(len(set(new["trades"].values())) == len(new["trades"]), STALE)
    require(
        not CoinSpecimen.objects.filter(sync_uuid__in=list(coins)).exclude(owner=user).exists(), STALE
    )
    changed = {
        str(x.sync_uuid)
        for x in CoinSpecimen.objects.filter(
            owner=user, pk__in=[l["source_specimen_id"] for l in links(user)]
        )
    }
    require(
        all(uid in coins and coins[uid] == old["coins"][uid] for uid in changed),
        "Замена затрагивает монеты магазина. Проверьте связи с товарами.",
    )
    helpers.resolve(user, new["helpers"])
    removed = [
        k[2:]
        for k in old["helpers"]["values"].keys() - new["helpers"]["values"].keys()
        if k.startswith("p:")
    ]
    require(
        not CoinQuestion.objects.filter(helper__owner=user, helper__public_id__in=removed).exists(),
        "У удаляемого помощника есть вопросы с фотографиями. Замена остановлена.",
    )
    return ids


@transaction.atomic
def replace(user, home, before, new, read):
    get_user_model().objects.select_for_update().get(pk=user.pk, is_active=True)
    backups = home / "backups"
    backups.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = backups / f"before-mirror-{uuid4().hex}.zip"
    helpers.index(user, True)
    wishes.index(user, True)
    write_archive(path, user)
    old = state(user)
    require(digest(old) == before, STALE)
    ids = validate(user, old, new)
    names = [path.name]
    if new["helpers"] != old["helpers"]:
        names.append(helpers.write(user, home, dict(target=new["helpers"]), old["helpers"]))
    existing = {str(c.sync_uuid): c for c in CoinSpecimen.objects.filter(owner=user)}
    trades = CoinSpecimenExchange.objects.filter(owner=user)
    for obj in trades.select_related("given", "received"):
        if new["trades"].get(str(obj.given.sync_uuid)) != str(obj.received.sync_uuid):
            obj.delete()
    for uid in existing.keys() - new["coins"].keys():
        existing.pop(uid).delete()
    for uid, c in new["coins"].items():
        if uid not in existing:
            existing[uid] = CoinSpecimen.objects.create(
                owner=user, sync_uuid=uid, issue_id=ids[wishes.identity(c["issue"])], **c["values"]
            )
        elif old["coins"][uid]["values"] != c["values"]:
            CoinSpecimen.objects.filter(owner=user, pk=existing[uid].pk).update(
                updated_at=timezone.now(), **c["values"]
            )
        obj = existing[uid]
        previous = old["coins"].get(uid, {}).get("photos", {})
        for side in previous.keys() - c["photos"].keys():
            obj.photos.filter(side=side).delete()
        for side, code in c["photos"].items():
            if previous.get(side) != code:
                raw = read(code)
                require(images.sha(raw) == code, images.STALE)
                obj.photos.update_or_create(
                    side=side, defaults=dict(image=raw, content_type=images.validate_image(raw))
                )
    for a, b in new["trades"].items():
        if old["trades"].get(a) != b:
            CoinSpecimenExchange.objects.create(owner=user, given=existing[a], received=existing[b])
    current = wishes.index(user)
    for k in current.keys() - new["wishes"].keys():
        CoinIssueWish.objects.filter(owner=user, pk=current[k]["ids"][0][0]).delete()
    for k, v in new["wishes"].items():
        if old["wishes"].get(k) != v:
            CoinIssueWish.objects.update_or_create(
                owner=user, issue_id=ids[k], defaults=dict(priority=v["priority"])
            )
    require(state(user) == new, "Проверка результата не пройдена. Транзакция отменена.")
    return names


def api(user, home, data, auth):
    try:
        return perform(user, home, data, auth)
    except (ValidationError, IntegrityError) as exc:
        raise CommandError("Данные не прошли проверку полей или связей. Замена отменена.") from exc


def perform(user, home, data, auth):
    require(user.get_username() == data["username"], STALE)
    action = data["action"]
    if action == "mirror_index":
        return dict(snapshot=state(user))
    folder = home / "mirror-parts"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    binding = digest([user.pk, auth])
    if action == "mirror_check":
        for path in folder.glob("*.part"):
            if path.exists() and time.time() - path.stat().st_mtime > TTL + 60:
                path.unlink(missing_ok=True)
        old, new = state(user), data["new"]
        require(digest(old) == data["before"] and old != new, STALE)
        validate(user, old, new)
        needed = sorted({i["new"] for i in diff(old, new)[1]})
        return dict(
            ticket=signing.dumps([binding, data["before"], digest(new), uuid4().hex, needed], salt=SALT)
        )
    ticket = data["ticket"]
    owner, before, after, nonce, needed = signing.loads(ticket, salt=SALT, max_age=TTL)
    require(owner == binding, STALE)

    def chunk(code, n):
        return folder / f"{nonce}-{code}-{n}.part"

    limit = (images.MAX_PHOTO_BYTES + images.CHUNK - 1) // images.CHUNK
    if action == "mirror_part":
        code, n = data["code"], data["number"]
        require(code in needed and type(n) is int and 0 <= n < limit, STALE)
        raw = base64.b64decode(data["chunk"], validate=True)
        require(0 < len(raw) <= images.CHUNK, STALE)
        chunk(code, n).write_bytes(raw)
        return dict(stored=True)
    require(action == "mirror_commit" and digest(data["new"]) == after, STALE)

    def read(code):
        require(code in needed, STALE)
        return b"".join(chunk(code, n).read_bytes() for n in range(limit) if chunk(code, n).exists())

    try:
        return dict(backups=replace(user, home, before, data["new"], read))
    finally:
        for path in folder.glob(nonce + "-*.part"):
            path.unlink(missing_ok=True)


def process_mirror(request, baseline, key, prefix):
    from django.conf import settings
    from .management.commands import sync_coin_collection as sync
    from .coin_sync_ui import panel
    from .coin_sync_all import success

    home = settings.MOONETA_SYNC_CLIENT_DIR
    users = baseline["users"]
    user = request.user
    stage = request.POST["stage"]
    require(
        not (home / "pending.json").exists(),
        "Сначала завершите незаконченный обмен через обычную сверку.",
    )

    def remote(action, **kwargs):
        return sync.remote(key, action=action, username=users["server"], **kwargs)

    def load(side):
        return state(user) if side == "local" else remote("mirror_index")["snapshot"]

    def target(action, **kw):
        if origin == "local":
            return remote(action, **kw)
        return api(user, home, dict(action=action, username=users["local"], **kw), digest(key))

    def advance(next_stage, **context):
        token = uuid4().hex
        cache.set(prefix + token, (next_stage, digest(baseline), plan), TTL)
        return panel(request, token=token, stage=next_stage, **context)

    if stage in ("mirror_local", "mirror_server"):
        origin = stage.split("_")[1]
        dest = "server" if origin == "local" else "local"
        new, old = load(origin), load(dest)
        if new == old:
            return panel(
                request,
                stage="preview",
                message="Данные совпадают. Выполните обычную сверку для обновления даты.",
            )
        summary, files = diff(old, new)
        ticket = target("mirror_check", before=digest(old), new=new)["ticket"]
        plan = dict(
            origin=origin,
            dest=dest,
            after=digest(new),
            before=digest(old),
            ticket=ticket,
            files=list({i["new"]: i for i in files}.values()),
            done=0,
        )
        return advance("mirror_apply", mirror_summary=summary, origin=SIDES[origin], dest=SIDES[dest])
    token = prefix + request.POST.get("token", "")
    entry = cache.get(token)
    require(entry and entry[:2] == (stage, digest(baseline)), STALE)
    require(
        stage == "mirror_batch" or (stage == "mirror_apply" and request.POST.get("mirror_ok") == "1"),
        "Подтвердите выбранное направление.",
    )
    cache.delete(token)
    plan = entry[2]
    origin = plan["origin"]
    files = plan["files"]
    ticket = plan["ticket"]
    for item in files[plan["done"] : plan["done"] + 2]:
        raw = (
            images.source(user, item)
            if origin == "local"
            else base64.b64decode(remote("photo_get", item=item, thumb=False)["image"], validate=True)
        )
        require(images.sha(raw) == item["new"], STALE)
        for pos in range(0, len(raw), images.CHUNK):
            target(
                "mirror_part",
                ticket=ticket,
                code=item["new"],
                number=pos // images.CHUNK,
                chunk=images.encode(raw[pos : pos + images.CHUNK]),
            )
        plan["done"] += 1
    if plan["done"] < len(files):
        return advance("mirror_batch", done=plan["done"], total=len(files))
    new = load(origin)
    require(digest(new) == plan["after"] and digest(load(plan["dest"])) == plan["before"], STALE)
    names = target("mirror_commit", ticket=ticket, new=new)["backups"]
    messages = [f"Копии на {SIDES[plan['dest']]} · " + ", ".join(names)]
    try:
        pair = sync.fetch(user, users["server"], key)
        wanted = wishes.read_pair(user, remote)
        people = helpers.pair(user, remote)
        photos = images.index(user)
        require(load("local") == new == load("server") and sync.identical(pair), STALE)
        require(helpers.checkpoint(home, users, people), STALE)
        wishes.save_common(home, users, wanted)
        return success(
            request,
            baseline,
            pair,
            len(slots(new)),
            messages,
            True,
            len(wanted["local"]),
            helpers.count(people),
            wanted["local"],
            people["local"],
            photos,
        )
    except Exception:
        return panel(
            request,
            applied=True,
            messages=messages,
            message="Замена записана. Итоговая сверка не завершена. Обновите страницу и проверьте обе стороны.",
        )

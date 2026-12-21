"""Private, installation-bound archives for a single collection."""
import hashlib
import json
import os
from zipfile import ZipFile

from django.contrib.auth import get_user_model
from django.core import signing
from django.core.management.base import CommandError
from django.core.serializers.json import DjangoJSONEncoder
from django.db.models import Q

from .models import (
    CoinCollectionPreset, CoinIssue, CoinIssueWish, CoinSpecimen,
    CoinSpecimenExchange, CoinSpecimenPhoto, Product,
)

MODELS = {
    "specimens": CoinSpecimen, "exchanges": CoinSpecimenExchange,
    "wishes": CoinIssueWish, "presets": CoinCollectionPreset, "photos": CoinSpecimenPhoto,
}
SALT = "mooneta.collection.backup.v1"


def require(condition, message):
    if not condition:
        raise CommandError(message)


def owner_for(username):
    user = get_user_model().objects.select_for_update().filter(username=username).first()
    require(user is not None, "Пользователь не найден.")
    return user


def scoped(model, user):
    key = "specimen__owner" if model is CoinSpecimenPhoto else "owner"
    return model.objects.select_for_update().filter(**{key: user}).order_by("pk")


def links(user):
    products = Product.objects.select_for_update().filter(source_specimen__owner=user).order_by("pk")
    return list(products.values("id", "source_specimen_id"))


def catalog(data):
    ids = {r["issue_id"] for key in ("specimens", "wishes") for r in data[key]}
    rows = CoinIssue.objects.filter(pk__in=ids).order_by("pk").values(
        "id", "coin_type_id", "title", "issuer", "denomination", "year", "mint", "variety", "catalog_number",
    )
    result = list(rows)
    require(len(result) == len(ids), "Часть выпусков отсутствует в каталоге.")
    return result


def snapshot(user, archive=None):
    data = {"format": SALT, "owner": user.pk, "username": user.get_username()}
    for key, model in MODELS.items():
        if key != "photos":
            data[key] = list(scoped(model, user).values())
    ids = {s["id"] for s in data["specimens"]}
    check_exchanges(user, data, ids)
    data["products"] = links(user)
    data["issues"] = catalog(data)
    data["photos"] = []
    # Fetch one blob at a time even with buffered MySQL cursors.
    photos = scoped(CoinSpecimenPhoto, user)
    for row in list(photos.values("id", "side", "content_type", "specimen_id")):
        image = bytes(photos.get(pk=row["id"]).image)
        row["sha256"] = hashlib.sha256(image).hexdigest()
        if archive is not None:
            archive.writestr(f"photos/{row['id']}", image)
        data["photos"].append(row)
    # Preserve timestamp microseconds, including optimistic concurrency revisions.
    for row in data["specimens"]:
        for name in ("created_at", "updated_at"):
            row[name] = row[name].isoformat()
    return json.loads(json.dumps(data, cls=DjangoJSONEncoder))


def check_exchanges(user, data, ids):
    for row in data["exchanges"]:
        require({row["given_id"], row["received_id"]} <= ids, "Обмен затрагивает чужой экземпляр.")
    other = CoinSpecimenExchange.objects.filter(Q(given__owner=user) | Q(received__owner=user)).exclude(owner=user)
    require(not other.exists(), "Найдена внешняя связь обмена.")


def photo_bytes(archive, row):
    image = archive.read(f"photos/{row['id']}")
    require(hashlib.sha256(image).hexdigest() == row["sha256"], "Нарушена целостность фотографии.")
    return image


def read_archive(archive, user):
    data = signing.loads(archive.read("collection.signed").decode("ascii"), salt=SALT)
    require(data["format"] == SALT and data["owner"] == user.pk and data["username"] == user.get_username(),
            "Архив другого владельца или версии.")
    names = ["collection.signed"] + [f"photos/{r['id']}" for r in data["photos"]]
    require(sorted(archive.namelist()) == sorted(names), "Неверный состав архива.")
    for row in data["photos"]:
        photo_bytes(archive, row)
    return data


def write_archive(path, user):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream, ZipFile(stream, "w") as archive:
            data = snapshot(user, archive)
            archive.writestr("collection.signed", signing.dumps(data, salt=SALT, compress=True))
        with ZipFile(path) as archive:
            require(read_archive(archive, user) == data, "Не удалось проверить резервную копию.")
        return data
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def validate(data, user):
    for wish in data["wishes"]:
        rank = wish.setdefault("priority", 0)  # Archives made before step 325.
        require(type(rank) is int and rank in CoinIssueWish.Priority.values, "Некорректный приоритет поиска.")
    ids = {row["id"] for row in data["specimens"]}
    current = dict(scoped(CoinSpecimen, user).values_list("pk", "sync_uuid"))
    for row in data["specimens"]:
        # Older archives predate sync_uuid. Never erase a live identity on restore.
        uid = current.get(row["id"])
        if uid and row.get("sync_uuid") not in (None, str(uid)):
            raise CommandError(f"UUID экземпляра №{row['id']} отличается от архива.")
        if not row.get("sync_uuid"):
            row["sync_uuid"] = str(uid) if uid else None
    check_exchanges(user, data, ids)
    require(data["issues"] == catalog(data), "Изменились выпуски каталога.")
    require(data["products"] == links(user), "Изменились связи с магазином. Восстановление остановлено.")
    for key, model in MODELS.items():
        rows = data[key]
        keys = {field.attname for field in model._meta.concrete_fields}
        if key == "photos":
            keys = keys - {"image"} | {"sha256"}
        for row in rows:
            require(set(row) == keys, f"Другая схема данных: {key}")
            own = row["specimen_id"] in ids if key == "photos" else row["owner_id"] == user.pk
            require(own, "В архиве есть чужие записи.")
        pks = [r["id"] for r in rows]
        require(len(set(pks)) == len(pks), "Повтор идентификатора.")
        owner = "specimen__owner" if key == "photos" else "owner"
        for start in range(0, len(pks), 500):
            collision = model.objects.filter(pk__in=pks[start:start + 500]).exclude(**{owner: user})
            require(not collision.exists(), f"Номера заняты другим владельцем: {key}")


def restore(archive, data, user):
    keep = {row["id"] for row in data["specimens"]}
    current = set(scoped(CoinSpecimen, user).values_list("pk", flat=True))
    for model in (CoinSpecimenExchange, CoinSpecimenPhoto, CoinIssueWish, CoinCollectionPreset):
        scoped(model, user).delete()
    # Never remove a specimen referenced by a shop listing.
    extra = sorted(current - keep)
    for start in range(0, len(extra), 500):
        subset = extra[start:start + 500]
        require(not Product.objects.filter(source_specimen_id__in=subset).exists(), "Есть ссылка магазина.")
        CoinSpecimen.objects.filter(owner=user, pk__in=subset).delete()
    CoinSpecimen.objects.filter(owner=user).update(purchase_request_id=None)
    for key, model in MODELS.items():
        for row in data[key]:
            attrs = row.copy()
            if key == "photos":
                attrs.pop("sha256")
                attrs["image"] = photo_bytes(archive, row)
            existing = key == "specimens" and row["id"] in current
            # As with Django fixtures, do not regenerate auto_now timestamps.
            model(**attrs).save_base(raw=True, force_insert=not existing, force_update=existing)
    require(snapshot(user) == data, "Проверка после восстановления не пройдена. Транзакция отменена.")

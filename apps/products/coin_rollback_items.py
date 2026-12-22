"""Restore local specimen records and image bytes without touching other sections."""
from zipfile import ZipFile

from . import coin_backup as db
from .coin_backup import require
from .models import CoinSpecimen, CoinSpecimenExchange, CoinSpecimenPhoto


def indexed(rows):
    return {r["id"]: r for r in rows}


def diff(now, goal):
    current, wanted = (indexed(d["specimens"]) for d in (now, goal))
    items, photos = [], []
    catalogues = [indexed(d["issues"]) for d in (now, goal)]
    for pk in sorted(current.keys() | wanted.keys()):
        old, new = current.get(pk), wanted.get(pk)
        if old == new:
            continue
        row = old or new
        issue = catalogues[0 if old else 1][row["issue_id"]]
        title = " · ".join(str(issue[k]) for k in ("issuer", "title", "year", "mint") if issue.get(k))
        if not new:
            action = "удалить с ПК"
        elif not old:
            action = "восстановить"
        else:
            fields = []
            for field in CoinSpecimen._meta.concrete_fields:
                k = field.attname
                if k not in ("updated_at", "created_at") and old[k] != new[k]:
                    fields.append(f"{field.verbose_name} · {old[k] if old[k] is not None else '—'} → {new[k] if new[k] is not None else '—'}")
            action = ", ".join(fields) or "вернуть время изменения"
        items.append(f"№{pk} · {title} · {action}")
    left, right = (indexed(d["exchanges"]) for d in (now, goal))
    for pk in sorted(left.keys() | right.keys()):
        if left.get(pk) != right.get(pk):
            for source, label in ((left, "удалить"), (right, "вернуть")):
                if pk in source:
                    r = source[pk]
                    items.append(f"Обмен №{pk} · {label} · №{r['given_id']} на №{r['received_id']}")
    a, b = ({(r["specimen_id"], r["side"]): r for r in d["photos"]} for d in (now, goal))
    for key in sorted(a.keys() | b.keys()):
        if a.get(key) != b.get(key):
            label = "восстановить" if key not in a else "удалить" if key not in b else "заменить"
            photos.append(f"№{key[0]} · {CoinSpecimenPhoto.Side(key[1]).label} · {label}")
    linked = any(pk not in current or pk not in wanted for pk, side in a.keys() | b.keys())
    return items, photos, linked


def restore(user, now, goal, path, selected):
    items = "specimens" in selected
    photos = "photos" in selected
    old, new = (indexed(d["specimens"]) for d in (now, goal))
    for pk in old.keys() & new.keys():
        require(old[pk]["sync_uuid"] == new[pk]["sync_uuid"] and old[pk]["issue_id"] == new[pk]["issue_id"],
                f"Изменился UUID или выпуск экземпляра №{pk}.")
    expected = dict(now)
    if items:
        require(now["products"] == goal["products"], "Изменились связи с магазином. Откат остановлен.")
        for link in now["products"]:
            pk = link["source_specimen_id"]
            require(pk in new and old[pk] == new[pk], f"Экземпляр №{pk} связан с магазином.")
        expected.update(specimens=goal["specimens"], exchanges=goal["exchanges"])
    if photos:
        expected["photos"] = goal["photos"]
    expected["issues"] = db.catalog(expected)
    catalog = indexed(expected["issues"])
    archived = indexed(goal["issues"])
    for row in goal["specimens"]:
        if not items and row["id"] not in old:
            continue
        require(catalog.get(row["issue_id"]) == archived[row["issue_id"]], "Изменился выпуск каталога.")
    db.validate(expected, user)
    if photos:
        current_images, saved_images = (indexed(d["photos"]) for d in (now, goal))
        changed = sorted(pk for pk, row in current_images.items() if saved_images.get(pk) != row)
        for start in range(0, len(changed), 500):
            db.scoped(CoinSpecimenPhoto, user).filter(pk__in=changed[start:start+500]).delete()
    if items:
        db.scoped(CoinSpecimenExchange, user).delete()
        extra = sorted(old.keys() - new.keys())
        for i in range(0, len(extra), 500):
            coins = CoinSpecimen.objects.filter(owner=user, pk__in=extra[i:i+500])
            require(not db.Product.objects.filter(source_specimen__in=coins).exists(), "Есть ссылка магазина.")
            coins.delete()
        requests = [pk for pk in old.keys() & new.keys()
                    if old[pk]["purchase_request_id"] != new[pk]["purchase_request_id"]]
        for start in range(0, len(requests), 500):
            CoinSpecimen.objects.filter(owner=user, pk__in=requests[start:start+500]).update(purchase_request_id=None)
        for row in goal["specimens"]:
            if old.get(row["id"]) == row:
                continue
            existing = row["id"] in old
            CoinSpecimen(**row).save_base(raw=True, force_insert=not existing, force_update=existing)
        for row in goal["exchanges"]:
            CoinSpecimenExchange(**row).save_base(raw=True, force_insert=True)
    if photos:
        with ZipFile(path) as archive:
            for row in goal["photos"]:
                if current_images.get(row["id"]) == row:
                    continue
                attrs = row.copy()
                attrs.pop("sha256")
                CoinSpecimenPhoto(**attrs, image=db.photo_bytes(archive, row)).save_base(raw=True, force_insert=True)
    require(db.snapshot(user) == expected, "Итог не совпал со снимком. Откат отменён.")

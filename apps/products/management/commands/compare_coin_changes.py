import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError
from django.template.loader import render_to_string
from apps.products.coin_sync import review

from .compare_coin_collections import read_snapshot
from .compare_coin_uuids import index_snapshot
from .preview_coin_merge import LABELS, fields

FIELD_NAMES = {
    **LABELS, "issue.title": "Выпуск", "issue.issuer": "Эмитент", "issue.year": "Год",
    "issue.mint": "Монетный двор", "issue.variety": "Разновидность",
    "issue.denomination": "Номинал", "issue.catalog_number": "Каталожный номер",
    "issue.country": "Страна", "issue.period": "Период", "issue.system": "Денежная система",
    "issue.denomination_slug": "Код номинала", "issue.category": "Вид чекана",
    "issue.type_title": "Тип", "issue.type_number": "Номер типа",
}
SIDES = ("base_local", "base_server", "local", "server")
STATUS = {
    "conflict": "Конфликт полей", "delete_edit": "Удаление и правка",
    "new_conflict": "Новый UUID с разными данными", "missing_local": "Отсутствует на ПК",
    "missing_server": "Отсутствует на сервере", "missing_both": "Нет с обеих сторон",
    "new_local": "Новый на ПК", "new_server": "Новый на сервере",
    "new_both": "Новый на обеих сторонах", "to_local": "Передать на ПК",
    "to_server": "Передать на сервер", "merge": "Совместимые правки",
    "review": "Проверить вручную", "same": "Изменено одинаково", "unchanged": "Без изменений",
}
CONFLICTS = {"conflict", "delete_edit", "new_conflict"}
DIRECTIONS = {"to_local": "Сервер → ПК", "to_server": "ПК → сервер", "same": "Уже совпадает",
              "conflict": "Нужен выбор", "review": "Проверить вручную"}
GROUPS = ({"purchase_price", "purchase_currency"},
          {"sold_on", "sale_price", "sale_currency", "exchanged_on", "cancelled_receipt"})


def stamp(snapshot):
    try:
        value = datetime.fromisoformat(snapshot["created_at"])
        if value.tzinfo is None:
            raise ValueError
        return value
    except (ValueError, KeyError, TypeError) as exc:
        raise CommandError("Не удалось проверить дату создания выгрузки.") from exc


def compare_fields(base, local, server):
    # A price with its currency and a transaction with its status must stay coherent.
    names = base.keys() | local.keys() | server.keys()
    groups = (*GROUPS, {k for k in names if k.startswith("issue.")})
    blocked = set()
    for group in groups:
        def values(data):
            return {k: data.get(k) for k in group}
        a, b, c = map(values, (base, local, server))
        if a != b and a != c and b != c:
            blocked.update(group)
    changes = []
    for key in sorted(names):
        old, left, right = (data.get(key) for data in (base, local, server))
        if old == left == right:
            continue
        if left == right:
            action = "same"
        elif key in blocked or (old != left and old != right):
            action = "conflict"
        elif key.startswith("issue.") or key in {"photos", "sold_on", "sale_price", "sale_currency",
                                                  "exchanged_on", "cancelled_receipt"}:
            action = "review"
        else:
            action = "to_local" if left == old else "to_server"
        changes.append(dict(field=key, label=FIELD_NAMES.get(key, key), base=old, local=left,
                            server=right, action=action, direction=DIRECTIONS[action]))
    return changes


def classify(before, left, right):
    if before is None:
        if not left or not right:
            return ("new_local" if left else "new_server"), []
        changes = compare_fields({}, fields(left), fields(right))
        conflicts = [c for c in changes if c["local"] != c["server"]]
        for c in conflicts:
            c.update(action="conflict", direction=DIRECTIONS["conflict"])
        return ("new_conflict" if conflicts else "new_both"), conflicts
    base = fields(before)
    if not left and not right:
        return "missing_both", []
    if not left or not right:
        remaining = fields(left or right)
        if remaining == base:
            return ("missing_server" if left else "missing_local"), []
        edits = compare_fields(base, remaining, remaining)
        for c in edits:
            c.update(action="conflict", direction=DIRECTIONS["conflict"])
            c["local" if not left else "server"] = None
        return "delete_edit", edits
    a, b = fields(left), fields(right)
    changes = compare_fields(base, a, b)
    if not changes:
        return "unchanged", []
    if any(c["action"] == "conflict" for c in changes):
        return "conflict", changes
    if a == b:
        return "same", changes
    if any(c["action"] == "review" for c in changes):
        return "review", changes
    if a == base or b == base:
        return ("to_local" if a == base else "to_server"), changes
    return "merge", changes


def reconcile(snapshots):
    ids = {k: UUID(v["snapshot_id"]) for k, v in snapshots.items()}
    if len(set(ids.values())) != 4:
        raise CommandError("Нужны четыре отдельные выгрузки. Проверьте имена файлов.")
    for side in ("local", "server"):
        if stamp(snapshots[side]) < stamp(snapshots["base_" + side]):
            raise CommandError(f"Текущая выгрузка {side} старше исходной.")
    old, mirror, pc, remote = [index_snapshot(snapshots[k], k) for k in SIDES]
    if old.keys() != mirror.keys() or any(fields(old[u]) != fields(mirror[u]) for u in old):
        raise CommandError("Контрольные выгрузки различаются. Нужна согласованная пара после синхронизации.")
    rows = []
    counts = Counter()
    for uid in sorted(old.keys() | pc.keys() | remote.keys()):
        before, left, right = old.get(uid), pc.get(uid), remote.get(uid)
        status, changes = classify(before, left, right)
        counts[status] += 1
        issue = (left or right or before)["issue"]
        rows.append(dict(uuid=uid, status=status, label=STATUS[status], issue=issue,
                         base_local_id=before and before["id"], base_server_id=mirror.get(uid, {}).get("id"),
                         local_id=left and left["id"], server_id=right and right["id"], changes=changes,
                         conflict=status in CONFLICTS))
    rows.sort(key=lambda r: (list(STATUS).index(r["status"]), r["issue"].get("title") or ""))
    return dict(format="mooneta-three-way-v1", snapshots={k: str(v) for k, v in ids.items()},
                dates={k: v["created_at"] for k, v in snapshots.items()}, counts=dict(counts),
                baseline=len(old), local=len(pc), server=len(remote), unchanged=counts["unchanged"],
                conflicts=sum(counts[k] for k in CONFLICTS), additions=counts["new_local"] + counts["new_server"],
                missing=sum(counts[k] for k in ("missing_local", "missing_server", "missing_both", "delete_edit")),
                rows=rows)


class Command(BaseCommand):
    help = "Сравнить изменения по UUID с последней согласованной парой выгрузок без БД."
    requires_system_checks = []

    def add_arguments(self, parser):
        for name in (*SIDES, "output"):
            parser.add_argument("--" + name.replace("_", "-"), type=Path, required=True)

    def handle(self, *args, **opts):
        snapshots = {k: read_snapshot(opts[k]) for k in SIDES}
        result = review(reconcile(snapshots), snapshots)
        html = render_to_string("coins/three_way.html", {"r": result})
        folder = opts["output"]
        try:
            folder.mkdir(mode=0o700)
            for name, content in (("review.html", html), ("changes.json", json.dumps(result, ensure_ascii=False, indent=2))):
                with (folder / name).open("x", encoding="utf-8") as file:
                    file.write(content)
        except OSError as exc:
            raise CommandError(f"Укажите новую папку: {exc}") from exc
        self.stdout.write("Было: {baseline}. ПК: {local}. Сервер: {server}. Без изменений: {unchanged}. "
                          "Новых с одной стороны: {additions}. Исчезло: {missing}. Конфликтов: {conflicts}.".format(**result))
        self.stdout.write(f"Базы не изменены. Отчёт: {folder / 'review.html'}")

import json
from pathlib import Path
from uuid import UUID, uuid5

from django.core.management.base import BaseCommand, CommandError
from django.template.loader import render_to_string

from .compare_coin_collections import comparable, grouped_rows, issue_key, read_snapshot
from .export_coin_collection import SPECIMEN_FIELDS

LABELS = dict(zip(SPECIMEN_FIELDS, (
    "Сохранность", "Чекан", "Место хранения", "Отметка", "Дата покупки",
    "Цена покупки", "Валюта покупки", "Источник", "Заметки", "Оценка",
    "Дата продажи", "Цена продажи", "Валюта продажи", "Дата обмена",
    "Получение отменено", "Создан", "Изменён",
), strict=True))
LABELS["photos"] = "Стороны фото"


def unique_keys(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("Повтор поля JSON")
    return result


def import_pairs(path, local, server):
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys)
        if not isinstance(data, dict) or data.get("format") != "mooneta-reconciliation-pairs-v1":
            raise ValueError("Неизвестный формат")
        if (data["local_snapshot"], data["server_snapshot"]) != (local["snapshot_id"], server["snapshot_id"]):
            raise ValueError("Решения относятся к другим выгрузкам или стороны перепутаны")
        ids = [{r["id"] for r in snap["specimens"]} for snap in (local, server)]
        same, different = set(), set()
        for name, target in (("pairs", same), ("different_pairs", different)):
            rows = data.get(name, [] if name == "different_pairs" else None)
            if not isinstance(rows, list):
                raise ValueError(name)
            for item in rows:
                a, b = item["local_id"], item["server_id"]
                for key, allowed in zip((a, b), ids):
                    if type(key) not in (str, int) or not str(key).isascii() or not str(key).isdigit() or int(key) not in allowed:
                        raise ValueError(f"Недопустимый номер в {name}: {key}")
                pair = int(a), int(b)
                if pair in same or pair in different:
                    raise ValueError(f"Повтор или противоречие для пары {pair}")
                target.add(pair)
        if len(dict(same)) != len(same) or len({b for a, b in same}) != len(same):
            raise ValueError("Один экземпляр подтверждён в нескольких парах")
        return sorted(same), sorted(different)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise CommandError(f"Ошибка файла решений: {exc}") from exc


def fields(row):
    values, photos = comparable(row)
    return {**values, "photos": sorted(photos), **{
        "issue." + key: value for key, value in row["issue"].items()
    }}


def differences(left, right):
    a, b = fields(left), fields(right)
    return [{"field": k, "label": LABELS.get(k, k), "local": a.get(k), "server": b.get(k)}
            for k in sorted(a.keys() | b.keys()) if a.get(k) != b.get(k)]


def preview(local, server, path):
    namespace = UUID(local["snapshot_id"])
    if namespace == UUID(server["snapshot_id"]):
        raise CommandError("Нужны две разные выгрузки.")
    left, right = [{r["id"]: r for r in snap["specimens"]} for snap in (local, server)]
    for records in (left, right):
        for row in records.values():
            if (not row["issue"] or not set(SPECIMEN_FIELDS).issubset(row["values"])
                    or not all(isinstance(side, str) for side in row["photos"])):
                raise CommandError(f"Неполная запись №{row['id']}")
    same, different = import_pairs(path, local, server)
    known = {}
    for side, records in (("local", left), ("server", right)):
        for pk, row in records.items():
            uid = row.get("sync_uuid")
            if uid is None:
                continue
            try:
                if str(UUID(uid)) != uid or side in known.get(uid, {}):
                    raise ValueError
            except (ValueError, TypeError, AttributeError) as error:
                raise CommandError(f"Некорректный или повторный UUID у №{pk}.") from error
            known.setdefault(uid, {})[side] = pk
    confirmed = set(same)
    for ids in known.values():
        if len(ids) == 2 and (ids["local"], ids["server"]) not in confirmed:
            raise CommandError(f"Подтвердите уже связанную пару ПК №{ids['local']} и сервер №{ids['server']}.")
    plan = dict(format="mooneta-merge-preview-v1", local_snapshot=str(namespace),
                server_snapshot=server["snapshot_id"], pairs=[], different_pairs=[],
                add_to_server=[], add_to_local=[], pending=[])
    for a, b in same:
        first, second = left[a].get("sync_uuid"), right[b].get("sync_uuid")
        if first and second and first != second:
            raise CommandError(f"ПК №{a} и сервер №{b} уже имеют разные UUID.")
        uid = first or second or str(uuid5(namespace, f"mooneta:{server['snapshot_id']}:{a}:{b}"))
        plan["pairs"].append(dict(local_id=a, server_id=b, uuid=uid,
                                  changes=differences(left[a], right[b])))
    rejected = set(different)
    for a, b in different:
        plan["different_pairs"].append(dict(local_id=a, server_id=b))
    used_left, used_right = {a for a, b in same}, {b for a, b in same}
    groups = grouped_rows(server)
    waiting = set()
    for a, row in left.items():
        if a in used_left:
            continue
        candidates = [r["id"] for r in groups.get(issue_key(row["issue"]), ())
                      if r["id"] not in used_right and (a, r["id"]) not in rejected]
        if candidates:
            plan["pending"].append(dict(local_id=a, server_ids=candidates))
            waiting.update(candidates)
        else:
            plan["add_to_server"].append(a)
    plan["add_to_local"] = sorted(right.keys() - used_right - waiting)
    return plan, left, right


class Command(BaseCommand):
    help = "Проверить решения и создать предварительный план объединения без обращения к БД."
    requires_system_checks = []

    def add_arguments(self, parser):
        for name in ("local", "server", "decisions", "output"):
            parser.add_argument("--" + name, required=True, type=Path)

    def handle(self, *args, **options):
        plan, left, right = preview(read_snapshot(options["local"]), read_snapshot(options["server"]),
                                    options["decisions"])
        report = render_to_string("coins/merge_preview.html", dict(
            plan=plan,
            to_local=[right[i] for i in plan["add_to_local"]],
            to_server=[left[i] for i in plan["add_to_server"]],
            matches=[(pair, left[pair["local_id"]]) for pair in plan["pairs"]],
            separate=[(left[p["local_id"]], right[p["server_id"]]) for p in plan["different_pairs"]],
            pending=[(left[p["local_id"]], p["server_ids"]) for p in plan["pending"]],
            conflicts=sum(bool(pair["changes"]) for pair in plan["pairs"]),
        ))
        folder = options["output"]
        try:
            folder.mkdir()
            (folder / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
            (folder / "preview.html").write_text(report, encoding="utf-8")
        except OSError as exc:
            raise CommandError(f"Укажите новую доступную папку: {exc}") from exc
        self.stdout.write(f"Общих UUID: {len(plan['pairs'])}. Отчёт: {folder / 'preview.html'}")

import json
from collections import deque
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.template.loader import render_to_string

from apps.products.models import CoinSpecimen
from .compare_coin_collections import read_snapshot
from .preview_coin_merge import fields, preview, unique_keys

STATUS = {"sold_on", "exchanged_on", "cancelled_receipt"}
SALE = {"sold_on", "sale_currency", "sale_price"}


def load(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys)
    except (OSError, ValueError) as error:
        raise CommandError(f"Ошибка чтения {path}: {error}") from error


def choices_for(plan, path):
    if not path:
        return {}
    data = load(path)
    try:
        if (data["format"] != "mooneta-field-decisions-v1"
                or any(data[k] != plan[k] for k in ("local_snapshot", "server_snapshot"))
                or not isinstance(data["decisions"], list)):
            raise ValueError
        expected = {(p["uuid"], d["field"]): d for p in plan["pairs"] for d in p["changes"]}
        result = {}
        for item in data["decisions"]:
            key = item["uuid"], item["field"]
            diff = expected.pop(key)
            source = item["source"]
            if source is None:
                if "value" in item:
                    raise ValueError
            elif (source not in ("local", "server") or type(item["value"]) is not type(diff[source])
                  or item["value"] != diff[source]):
                raise ValueError
            result[key] = source
        if expected:
            raise ValueError
        return result
    except (KeyError, TypeError, ValueError) as error:
        raise CommandError("Решения полей повреждены или не соответствуют плану. Скачайте JSON заново.") from error


def possible_matches(pending):
    # Find augmenting paths so a server specimen can only reduce the total once.
    edges = {p["local_id"]: p["server_ids"] for p in pending}
    owner = {}
    for start in edges:
        queue = deque([start])
        via = {start: None}
        while queue:
            a = queue.popleft()
            for b in edges[a]:
                if b not in owner:
                    while True:
                        owner[b] = a
                        if a == start:
                            break
                        a, b = via[a]
                    queue.clear()
                    break
                if owner[b] not in via:
                    via[owner[b]] = a, b
                    queue.append(owner[b])
    return len(owner)


def problems(values, missing):
    errors = []
    if not STATUS & missing and sum(bool(values[k]) for k in STATUS) > 1:
        errors.append("Несовместимые статусы продажи, обмена или отменённого получения")
    if not SALE & missing:
        sale = [bool(values["sold_on"]), values["sale_price"] is not None, bool(values["sale_currency"])]
        if any(sale) and not all(sale):
            errors.append("Для продажи нужны дата, цена и валюта вместе")
    for name in ("sale_price", "purchase_price", "sale_currency", "purchase_currency",
                 "sold_on", "exchanged_on", "purchase_date", "estimated_value"):
        if name in missing or values[name] in (None, ""):
            continue
        field = CoinSpecimen._meta.get_field(name)
        try:
            field.clean(values[name], None)
        except (ValidationError, TypeError, ValueError):
            errors.append(f"Проверьте поле «{field.verbose_name}»")
    return errors


def audit(plan, left, right, sources):
    maximum = len(left) + len(right) - len(plan["pairs"])
    result = dict(format="mooneta-merge-check-v1", local_snapshot=plan["local_snapshot"],
                  server_snapshot=plan["server_snapshot"], local=len(left), server=len(right),
                  matched=len(plan["pairs"]), separate=len(plan["different_pairs"]),
                  pending=plan["pending"], add_to_local=plan["add_to_local"],
                  add_to_server=plan["add_to_server"], minimum=maximum - possible_matches(plan["pending"]),
                  maximum=maximum, total=None if plan["pending"] else maximum,
                  pairs=[], errors=[], warnings=[], unresolved=0, resolved=0)
    active = 0

    def inspect(label, values, missing):
        nonlocal active
        errors = problems(values, missing)
        if errors:
            result["errors"].append(dict(record=label, messages=errors))
        if not any(values[k] for k in STATUS):
            active += 1

    for side, records, ids in (("ПК", left, plan["add_to_server"]), ("Сервер", right, plan["add_to_local"])):
        for i in ids:
            inspect(f"{side} №{i}", fields(records[i]), set())
    for pair in plan["pairs"]:
        a, b = pair["local_id"], pair["server_id"]
        values = fields(left[a])
        missing, decisions = set(), []
        for diff in pair["changes"]:
            key = diff["field"]
            source = sources.get((pair["uuid"], key))
            decision = dict(field=key, label=diff["label"], source=source)
            if source:
                decision["value"] = values[key] = diff[source]
                result["resolved"] += 1
            else:
                missing.add(key)
                result["unresolved"] += 1
            decisions.append(decision)
        label = f"ПК №{a} / сервер №{b}"
        inspect(label, values, missing)
        for prefix, title in (("sale", "продажи"), ("purchase", "покупки")):
            price, currency = prefix + "_price", prefix + "_currency"
            if missing.intersection({price, currency}):
                continue
            chosen = values[price], values[currency]
            originals = [row["values"] for row in (left[a], right[b])]
            if all(chosen != (row[price], row[currency]) for row in originals):
                result["warnings"].append(f"{label} · цена и валюта {title} взяты из разных источников")
        result["pairs"].append(dict(local_id=a, server_id=b, uuid=pair["uuid"], decisions=decisions))
    result["ready"] = not (result["pending"] or result["unresolved"] or result["errors"])
    result["active"] = active if result["ready"] else None
    result["inactive"] = maximum - active if result["ready"] else None
    return result


class Command(BaseCommand):
    help = "Итоговая проверка плана объединения без обращения к базам."
    requires_system_checks = []

    def add_arguments(self, parser):
        for name in ("local", "server", "decisions", "plan", "fields", "output"):
            parser.add_argument("--" + name, required=name != "fields", type=Path)

    def handle(self, *args, **opts):
        plan, left, right = preview(read_snapshot(opts["local"]), read_snapshot(opts["server"]), opts["decisions"])
        if json.dumps(load(opts["plan"]), sort_keys=True) != json.dumps(plan, sort_keys=True):
            raise CommandError("План отличается от пересчитанного. Создайте отчёт шага 264 заново.")
        result = audit(plan, left, right, choices_for(plan, opts["fields"]))
        html = render_to_string("coins/merge_check.html", {"r": result})
        folder = opts["output"]
        try:
            folder.mkdir()
            (folder / "check.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
            (folder / "check.html").write_text(html, encoding="utf-8")
        except OSError as error:
            raise CommandError(f"Нужна новая доступная папка: {error}") from error
        status = "Проверка пройдена" if result["ready"] else "Остались вопросы"
        self.stdout.write(f"{status}. Отчёт: {folder / 'check.html'}")

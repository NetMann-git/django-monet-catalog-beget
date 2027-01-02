"""Read-only comparison against approved catalog rules. No command execution."""
from collections import defaultdict

from django.db import transaction

from .management.commands.merge_issues449 import expected
from .models import CoinType
from .plan449 import PLAN as MERGES, current_label
from .plan457 import PLAN as ISRAEL
from .templatetags.additional_issues import RULES, type_key
from .varieties447 import PLAN as NAMES


def check_name(rule, rows):
    final = current_label(tuple(rule["key"]), dict(rule, variety=rule["new"]))
    found = [i for i in rows if i.variety in (rule["old"], rule["new"], final)]
    if len(found) != 1:
        return "review", f"Ожидалась разновидность «{final}». Совпадений · {len(found)}"
    item = found[0]
    amounts = dict.fromkeys(("mintage_unc", "mintage_bu", "mintage_proof"))
    amounts.update({k + "_unknown": False for k in amounts})
    amounts.update(rule["amounts"])
    if any(getattr(item, k) != v for k, v in amounts.items()):
        return "review", f"ID {item.pk} · расходятся тиражи «{final}»"
    if item.variety == rule["old"]:
        return "old", f"«{item.variety}» → «{final}»"
    return "ok", ""


def check_group(rule, rows):
    actual = {i.variety: i for i in rows}
    if len(actual) != len(rows):
        return "review", "Повтор разновидности"
    for state, status in (("after", "ok"), ("before", "old")):
        if set(actual) != {i["variety"] for i in rule[state]}:
            continue
        differences = [f"ID {actual[i['variety']].pk} · {key}"
                       for i in rule[state] for key, value in expected(i).items()
                       if getattr(actual[i["variety"]], key) != value]
        if differences:
            return "review", "Отличаются поля · " + ", ".join(differences)
        return status, "Сохранились исходные строки" if status == "old" else ""
    return "review", "Проверьте состав разновидностей и монетный двор"


def check_sets(rule, rows):
    names = [i.variety for i in rows]
    if all(names.count(rule[k]) == 1 for k in ("parent", "child")):
        return "ok", ""
    return "review", f"Нужна однозначная пара · {rule['name']} · {rule['child']}"


def check_year(rule, rows):
    if len(rows) == 1 and rows[0].year == 2024:
        return "ok", ""
    if len(rows) == 1 and rows[0].year == 2025:
        return "old", "Указан 2025 год вместо 2024"
    return "review", "Ожидается один выпуск 2024 года"


AUSTRIA = [dict(key=["austria", "ucoin-311", "euro", "5-euro", f"UC# {n}"], year=2024, mint="")
           for n in (394, 395)]
CHECKS = (
    ("447", "Названия и тиражи", NAMES, check_name),
    ("449", "Словения, Люксембург и Мальта", MERGES, check_group),
    ("450", "Израиль · дополнительные выпуски", RULES, check_sets),
    ("457", "Израиль · исправление двух групп", ISRAEL, check_group),
    ("Австрия", "Мы — чемпионы · год выпуска", AUSTRIA, check_year),
)


@transaction.atomic
def corrections():
    numbers = {r["key"][-1] for _, _, rules, _ in CHECKS for r in rules}
    by_key = defaultdict(list)
    for coin in (CoinType.objects.filter(catalog_number__in=numbers)
                 .select_related("denomination__currency_system__period__country")
                 .prefetch_related("issues").order_by("pk")):
        by_key[type_key(coin)].append(coin)
    result = []
    for step, title, rules, check in CHECKS:
        group = dict(step=step, title=title, total=len(rules), ok=0, old=0, review=0, problems=[])
        for r in rules:
            types = by_key[tuple(r["key"])]
            if check is check_year:
                types = [t for t in types if t.category == CoinType.Category.COLLECTOR]
            pk, ids = None, []
            if len(types) != 1:
                status, reason = "review", f"Найдено типов · {len(types)}"
            else:
                coin = types[0]
                pk = coin.pk
                years = (2024, 2025) if check is check_year else (r["year"],)
                rows = [i for i in coin.issues.all() if i.year in years and i.mint == r["mint"]
                        and (check is not check_year or not i.variety)]
                ids = sorted(i.pk for i in rows)
                status, reason = check(r, rows)
            group[status] += 1
            if status != "ok":
                label = " · ".join(filter(None, [*r["key"], str(r["year"]), r["mint"]]))
                group["problems"].append(dict(pk=pk, ids=ids, label=label, reason=reason, old=status == "old"))
        result.append(group)
    return result

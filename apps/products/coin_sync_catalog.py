"""Read-only, owner-authenticated comparison of the references used in a sync."""

from collections import defaultdict

from . import coin_sync_helpers as helpers, coin_sync_wishes as wishes
from .coin_backup import require
from .coin_collection import ISSUE_PERIOD
from .models import CoinIssue, Denomination
from .management.commands.export_coin_collection import issue_snapshot
from .management.commands.preview_coin_sync import complete, signature, BASE, TYPE

FIELDS = BASE + TYPE
LABELS = (
    "Эмитент",
    "Номинал",
    "Название",
    "Номер",
    "Год",
    "Двор",
    "Разновидность",
    "Страна",
    "Период",
    "Система",
    "Код номинала",
    "Чекан",
    "Тип",
    "Номер типа",
)
SIDES = {"local": "ПК", "server": "Beget"}


def describe(issue):
    return " · ".join(
        str(issue.get(k))
        for k in (
            "issuer",
            "period",
            "denomination",
            "title",
            "year",
            "mint",
            "variety",
            "catalog_number",
        )
        if issue.get(k)
    )


def inspect(issues, scopes):
    require(
        isinstance(issues, list)
        and isinstance(scopes, list)
        and len(issues) <= 500
        and len(scopes) <= 500
        and all(isinstance(s, str) for s in scopes)
        and all(isinstance(i, dict) and set(i) <= set(FIELDS) for i in issues),
        helpers.CATALOG,
    )
    by_code = defaultdict(list)
    by_year = defaultdict(list)
    years = {i["year"] for i in issues if complete(i)}
    rows = (
        CoinIssue.objects.filter(year__in=years)
        .select_related(ISSUE_PERIOD + "__country")
        .order_by("pk")
    )
    for row in rows.iterator(chunk_size=500):
        entry = issue_snapshot(row)
        by_code[wishes.identity(entry)].append(row.pk)
        by_year[row.year].append((row.pk, signature(entry)))
    errors = {}
    for i in issues:
        k = wishes.identity(i)
        if not complete(i):
            errors[k] = "Неполное описание выпуска"
        elif len(by_code[k]) > 1:
            errors[k] = "Дубли выпуска · ID " + ", ".join(map(str, by_code[k][:10]))
        elif not by_code[k]:
            errors[k] = "Нет точного совпадения"
            wanted = signature(i)
            options = []
            for pk, actual in by_year[i["year"]]:
                if len(actual) != len(wanted) or actual[:2] != wanted[:2]:
                    continue
                differences = [
                    f'{label} «{a or "—"}» → «{b or "—"}»'
                    for label, a, b in zip(LABELS, wanted, actual)
                    if a != b
                ]
                if len(differences) <= 3:
                    options.append((len(differences), pk, ", ".join(differences)))
            if options:
                _, pk, details = min(options)
                errors[k] += f". Похожий выпуск №{pk} · {details}"
    ids = defaultdict(list)
    if scopes:
        for d in Denomination.objects.select_related("currency_system__period__country"):
            ids[helpers.denomination(d)].append(d.pk)
    for code in scopes:
        if len(ids[code]) != 1:
            errors[code] = (
                "Нет номинала"
                if not ids[code]
                else "Дубли номинала · ID " + ", ".join(map(str, ids[code][:10]))
            )
    return errors


def compare(remote, plan, wishlist, report, pair):
    snapshots = plan["snapshots"]
    issues = {k: v for snap in snapshots.values() for k, v in snap["issues"].items()}
    scopes = {
        d
        for snap in snapshots.values()
        for key, value in snap["values"].items()
        if key.startswith("p:")
        for d in value["scope"]
    }
    for row in wishlist["rows"]:
        issues[row["code"]] = row["issue"]
    extra = {}
    for side in SIDES:
        for k, item in wishlist["pair"][side].items():
            if len(item["ids"]) != 1:
                extra[side, k] = "Повторные отметки «Хочу купить»"
                issues[k] = item["issue"]
    maps = [{r["sync_uuid"]: r["issue"] for r in pair[s]["specimens"]} for s in SIDES]
    incoming = {}
    for uid in maps[0].keys() ^ maps[1].keys():
        issue = maps[0].get(uid) or maps[1][uid]
        incoming[uid] = wishes.identity(issue)
        issues[incoming[uid]] = issue
    entries = list(issues.values())
    codes = sorted(scopes)
    errors = {}
    for n in range(0, max(len(entries), len(codes)), 500):
        args = dict(issues=entries[n : n + 500], scopes=codes[n : n + 500])
        for side in SIDES:
            answer = inspect(**args) if side == "local" else remote("catalog_check", **args)["problems"]
            for k, reason in answer.items():
                errors[side, k] = reason
    bad = {k for _, k in errors}
    affected = set()
    for snap in snapshots.values():
        for key, value in snap["values"].items():
            if key.startswith("p:") and bad.intersection(value["scope"]):
                affected.add(key[2:])
    skipped = 0
    for row in plan["rows"]:
        keys = [key.split(":") for key in row["keys"]]
        if any(
            (p[0] != "p" and p[-1] in bad) or (p[0] in ("h", "p") and p[1] in affected) for p in keys
        ):
            row["blocked"] = True
            skipped += 1
            plan["counts"][{"": "choices", "local": "server", "server": "local"}[row["source"]]] -= 1
    for row in report["rows"]:
        if incoming.get(row["uuid"]) in bad:
            row.update(defer=True, choices=[])
            skipped += 1
    for row in wishlist["rows"]:
        if row["code"] in bad:
            require(row["blocked"], "Каталог изменился во время проверки. Повторите сверку.")
    errors.update(extra)
    problems = [
        dict(
            side=SIDES[s], label=describe(issues[k]) if k in issues else "Номинал · " + k, reason=reason
        )
        for (s, k), reason in sorted(errors.items())
    ]
    return dict(
        problems=problems,
        issues=len(entries),
        scopes=len(codes),
        skipped=skipped + wishlist["counts"]["blocked"],
    )

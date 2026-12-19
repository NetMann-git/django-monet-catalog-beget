"""Plan regular sync from a verified three-way comparison."""
from .coin_backup import require

FORMAT = "mooneta-sync-package-v1"
EDITABLE = frozenset(("condition", "finish", "storage_location", "intent", "purchase_date",
                      "purchase_price", "purchase_currency", "source", "notes", "estimated_value"))
MONEY = {"purchase_price", "purchase_currency"}


def review(result, snapshots):
    from .management.commands.prepare_coin_uuids import digest
    result["review_id"] = digest(result)
    records = {side: {r["sync_uuid"]: r for r in snapshots[side]["specimens"]}
               for side in ("local", "server")}
    count = 0
    for row in result["rows"]:
        choices = {}
        row["choices"] = []
        left, right = (records[k].get(row["uuid"]) for k in ("local", "server"))
        if bool(left) != bool(right):
            source = left or right
            values = source["values"]
            if source["photos"] or values["sold_on"] or values["exchanged_on"] or values["cancelled_receipt"]:
                row["defer"] = True
                continue
        if row["status"] in ("missing_local", "missing_server", "delete_edit"):
            choices["restore"] = "Восстановить отсутствующий экземпляр"
        elif row["status"] != "missing_both":
            for c in row["changes"]:
                if c["local"] == c["server"]:
                    continue
                if c["field"] not in EDITABLE:
                    row["defer"] = True
                    choices.clear()
                    break
                if c["action"] == "conflict":
                    if c["field"] in MONEY:
                        choices["money"] = "Цена и валюта покупки"
                    else:
                        choices[c["field"]] = c["label"]
        for field, label in choices.items():
            row["choices"].append(dict(key=row["uuid"] + "/" + field, label=label, field=field))
            count += 1
    result["choice_count"] = count
    return result


def make_packages(report, snapshots, decisions, users):
    from .management.commands.prepare_coin_uuids import digest
    from .management.commands.prepare_coin_import import check_values
    expected = {item["key"]: item["field"] for row in report["rows"] for item in row["choices"]}
    choices = {}
    if decisions is not None:
        require(isinstance(decisions, dict) and decisions.get("format") == "mooneta-sync-choices-v1"
                and decisions.get("review_id") == report["review_id"], "Решения относятся к другому отчёту.")
        choices = decisions.get("choices")
    require(isinstance(choices, dict) and choices.keys() == expected.keys(),
            "Скачайте полный файл решений из нового отчёта шага 272.")
    for key, field in expected.items():
        allowed = ("restore", "skip") if field == "restore" else ("local", "server", "skip")
        require(choices[key] in allowed, f"Неверное решение: {key}")
    by_side = {side: {r["sync_uuid"]: r for r in snapshots[side]["specimens"]} for side in users}
    packages = {side: dict(format=FORMAT, side=side, username=users[side], snapshots=report["snapshots"],
                           review_id=report["review_id"], decisions_id=digest(choices),
                           baseline={u: digest(r) for u, r in records.items()}, updates={}, incoming=[],
                           deferred=[]) for side, records in by_side.items()}
    for row in report["rows"]:
        uid = row["uuid"]
        if row["status"] in ("missing_both", "same", "unchanged", "new_both"):
            continue
        selected = {c["field"]: choices[c["key"]] for c in row["choices"]}
        left, right = by_side["local"].get(uid), by_side["server"].get(uid)
        skip = row.get("defer") or "skip" in selected.values()
        if not skip and (not left or not right):
            source = left or right
            values = source["values"]
            if source["photos"] or values["exchanged_on"] or values["cancelled_receipt"] or values["sold_on"]:
                skip = True
            else:
                check_values(source)
                packages["server" if left else "local"]["incoming"].append(source)
                continue
        if skip:
            for data in packages.values():
                data["deferred"].append(uid)
            continue
        for c in row["changes"]:
            if c["local"] == c["server"]:
                continue
            field = c["field"]
            require(field in EDITABLE, "Недопустимое поле.")
            source = selected.get("money" if field in MONEY else field)
            if source is None:
                source = {"to_server": "local", "to_local": "server"}[c["action"]]
            target = "server" if source == "local" else "local"
            packages[target]["updates"].setdefault(uid, {})[field] = c[source]
    return packages

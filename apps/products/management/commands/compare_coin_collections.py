import json
from collections import defaultdict
from pathlib import Path
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError
from django.template.loader import render_to_string


def read_snapshot(path):
    try:
        snapshot = json.loads(path.read_text(encoding="utf-8-sig"))
        if snapshot["format"] != "mooneta-specimen-snapshot-v1":
            raise ValueError
        UUID(snapshot["snapshot_id"])
        ids = set()
        for row in snapshot["specimens"]:
            if type(row["id"]) is not int or row["id"] < 1 or row["id"] in ids:
                raise ValueError
            ids.add(row["id"])
            if not isinstance(row["issue"], dict) or not isinstance(row["values"], dict) or not isinstance(row["photos"], list):
                raise ValueError
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise CommandError(f"Некорректная выгрузка: {path}") from error
    return snapshot


def issue_key(issue):
    def normalized(field):
        return " ".join(str(issue.get(field) or "").casefold().replace("ё", "е").split())

    release = tuple(map(normalized, ("year", "mint", "variety")))
    if issue.get("country"):
        context = tuple(map(normalized, ("country", "period", "system", "denomination_slug", "category")))
        return ("catalog", *context, normalized("type_number") or normalized("type_title"), *release)
    return ("legacy", *map(normalized, ("issuer", "denomination", "title", "catalog_number")), *release)


def grouped_rows(snapshot):
    groups = defaultdict(list)
    for row in snapshot["specimens"]:
        groups[issue_key(row["issue"])].append(row)
    return groups


def comparable(row):
    # Local identifiers and technical timestamps do not describe the specimen.
    return (
        {key: value for key, value in row["values"].items() if key not in {"issue_id", "created_at", "updated_at"}},
        row["photos"],
    )


class Command(BaseCommand):
    help = "Создать офлайн-отчёт для ручной сверки двух выгрузок коллекции."

    def add_arguments(self, parser):
        parser.add_argument("--local", required=True, type=Path)
        parser.add_argument("--server", required=True, type=Path)
        parser.add_argument("--output", required=True, type=Path)

    def handle(self, *args, **options):
        local = read_snapshot(options["local"])
        server = read_snapshot(options["server"])
        if local["snapshot_id"] == server["snapshot_id"]:
            raise CommandError("Укажите две отдельные выгрузки.")
        local_groups = grouped_rows(local)
        server_groups = grouped_rows(server)
        groups = []
        for key in sorted(local_groups.keys() | server_groups.keys()):
            left, right = local_groups.get(key, []), server_groups.get(key, [])
            groups.append({
                "issue": (left or right)[0]["issue"], "local": left, "server": right,
                "same": len(left) == len(right) == 1 and comparable(left[0]) == comparable(right[0]),
            })
        report = render_to_string("coins/collection_reconciliation.html", {
            "groups": groups, "local": local, "server": server,
        })
        try:
            with options["output"].open("x", encoding="utf-8") as file:
                file.write(report)
        except OSError as error:
            raise CommandError(str(error)) from error
        self.stdout.write(f"Групп выпусков в отчёте: {len(groups)}.")

import json
from pathlib import Path
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError
from django.template.loader import render_to_string

from .compare_coin_collections import read_snapshot
from .export_coin_collection import SPECIMEN_FIELDS
from .preview_coin_merge import differences


def index_snapshot(snapshot, side):
    records = {}
    for row in snapshot["specimens"]:
        uid = row.get("sync_uuid")
        try:
            parsed = UUID(uid)
            if not parsed.int or str(parsed) != uid:
                raise ValueError
        except (ValueError, TypeError, AttributeError) as error:
            raise CommandError(f"{side}, №{row['id']}: отсутствует или неверен sync_uuid. "
                               "Проверьте шаг 267 и создайте свежую выгрузку.") from error
        if uid in records:
            raise CommandError(f"{side}: один UUID у №{records[uid]['id']} и №{row['id']}.")
        if (not row["issue"] or not set(SPECIMEN_FIELDS).issubset(row["values"])
                or not all(isinstance(s, str) for s in row["photos"])):
            raise CommandError(f"{side}: неполная запись №{row['id']}.")
        records[uid] = row
    return records


def compare(local, server):
    if UUID(local["snapshot_id"]) == UUID(server["snapshot_id"]):
        raise CommandError("Выберите две разные выгрузки.")
    left = index_snapshot(local, "Компьютер")
    right = index_snapshot(server, "Сервер")
    common = sorted(left.keys() & right.keys())
    pairs = [dict(uuid=uid, local_id=left[uid]["id"], server_id=right[uid]["id"],
                  changes=differences(left[uid], right[uid])) for uid in common]
    only_local = [row for uid, row in left.items() if uid not in right]
    only_server = [row for uid, row in right.items() if uid not in left]
    plan = dict(format="mooneta-merge-preview-v1", local_snapshot=local["snapshot_id"],
                server_snapshot=server["snapshot_id"], pairs=pairs, pending=[], different_pairs=[],
                add_to_server=[row["id"] for row in only_local],
                add_to_local=[row["id"] for row in only_server])
    matches = [(p, left[p["uuid"]]) for p in pairs]
    conflicts = sum(bool(p["changes"]) for p in pairs)
    stats = dict(local=len(left), server=len(right), common=len(common),
                 identical=len(common) - conflicts, conflicts=conflicts, total=len(left.keys() | right.keys()))
    return dict(plan=plan, matches=matches, only_local=only_local, only_server=only_server,
                stats=stats, conflicts=conflicts, fields_only=True)


class Command(BaseCommand):
    help = "Сопоставить две выгрузки по постоянным UUID без доступа к базам."
    requires_system_checks = []

    def add_arguments(self, parser):
        for name in ("local", "server", "output"):
            parser.add_argument("--" + name, type=Path, required=True)

    def handle(self, *args, **opts):
        ctx = compare(read_snapshot(opts["local"]), read_snapshot(opts["server"]))
        result = dict(ctx["plan"], stats=ctx["stats"], format="mooneta-uuid-comparison-v1")
        for key in ("only_local", "only_server"):
            result[key] = [dict(id=r["id"], uuid=r["sync_uuid"]) for r in ctx[key]]
        files = {
            "review.html": render_to_string("coins/uuid_review.html", ctx),
            "comparison.json": json.dumps(result, indent=2, ensure_ascii=False),
            "plan.json": json.dumps(ctx["plan"], indent=2, ensure_ascii=False),
        }
        if ctx["conflicts"]:
            files["fields.html"] = render_to_string("coins/merge_preview.html", ctx)
        folder = opts["output"]
        try:
            folder.mkdir()
            for name, content in files.items():
                with (folder / name).open("x", encoding="utf-8") as file:
                    file.write(content)
        except OSError as error:
            raise CommandError(f"Укажите новую папку для отчёта: {error}") from error
        self.stdout.write("ПК: {local}. Сервер: {server}. Общих UUID: {common}. "
                          "С различиями: {conflicts}. Уникальных: {total}.".format(**ctx["stats"]))
        self.stdout.write(f"Базы не изменены. Отчёт: {folder / 'review.html'}")

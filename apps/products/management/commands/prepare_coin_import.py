import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.products.coin_backup import require
from .check_coin_merge import load, problems
from .compare_coin_collections import read_snapshot
from .export_coin_collection import SPECIMEN_FIELDS
from .export_sync_catalog import catalog_rows
from .prepare_coin_uuids import digest
from .preview_coin_sync import Catalog, build, read_catalog

FORMAT = "mooneta-initial-import-v1"


def check_values(row):
    values = row["values"]
    require(set(values) == set(SPECIMEN_FIELDS), "Состав полей выгрузки изменён.")
    require(not row["photos"] and not values["exchanged_on"] and not values["cancelled_receipt"],
            f"№{row['id']}: фото или обмен требуют отдельного переноса. Весь пакет остановлен.")
    require(not problems(values, set()), f"№{row['id']}: несогласованные поля экземпляра.")


def package(plan, side, username, source, target):
    records = {row["sync_uuid"]: row for row in source["specimens"]}
    incoming = []
    for action in plan["actions"]:
        if action["to"] != side:
            continue
        row = records[action["uuid"]]
        check_values(row)
        incoming.append(dict(row, target_issue_id=action["target_issue_id"]))
    return dict(format=FORMAT, side=side, username=username,
                local_snapshot=plan["local_snapshot"], server_snapshot=plan["server_snapshot"],
                baseline={r["sync_uuid"]: digest(r) for r in target["specimens"]},
                incoming=incoming, total=plan["stats"]["total"])


class Command(BaseCommand):
    help = "Перепроверить план 269 и подготовить пакеты добавления. Без записи в базы."
    requires_system_checks = []

    def add_arguments(self, parser):
        for name in ("local", "server", "server-catalog", "plan", "output"):
            parser.add_argument("--" + name, type=Path, required=True)
        for side in ("local", "server"):
            parser.add_argument("--" + side + "-user", required=True)

    def handle(self, *args, **opts):
        local = read_snapshot(opts["local"])
        server = read_snapshot(opts["server"])
        remote, created = read_catalog(opts["server_catalog"])
        plan = build(local, server, Catalog(catalog_rows()), remote)
        plan["server_catalog_at"] = created
        require(digest(plan) == digest(load(opts["plan"])), "План изменился. Повторите шаг 269.")
        require(not plan["stats"]["blocked"] and not plan["stats"]["shared_review"],
                "В плане есть конфликты. Сначала устраните их.")
        packages = [package(plan, "local", opts["local_user"], server, local),
                    package(plan, "server", opts["server_user"], local, server)]
        try:
            opts["output"].mkdir(mode=0o700)
            for data in packages:
                path = opts["output"] / (data["side"] + ".json")
                with path.open("x", encoding="utf-8") as file:
                    json.dump(data, file, ensure_ascii=False, indent=2)
                self.stdout.write(f"{path.name} · добавить {len(data['incoming'])} · код {digest(data)}")
        except OSError as exc:
            raise CommandError(f"Укажите новую папку: {exc}") from exc

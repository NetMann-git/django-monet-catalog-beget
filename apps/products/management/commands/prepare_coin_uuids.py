import hashlib
import json
from pathlib import Path
from uuid import UUID, uuid5

from django.core.management.base import BaseCommand, CommandError
from django.core.serializers.json import DjangoJSONEncoder

from .check_coin_merge import audit, choices_for, load
from .compare_coin_collections import read_snapshot
from .preview_coin_merge import preview

FORMAT = "mooneta-uuid-map-v1"


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, cls=DjangoJSONEncoder).encode()).hexdigest()


def fingerprint(row):
    return digest({key: row[key] for key in ("id", "issue", "values", "photos")})


def assignments(plan, records, side):
    namespace = UUID(plan[side + "_snapshot"])
    paired = {pair[side + "_id"]: pair["uuid"] for pair in plan["pairs"]}
    rows = []
    for pk, row in records.items():
        uid = paired.get(pk) or row.get("sync_uuid") or str(uuid5(namespace, f"mooneta:{side}:{pk}"))
        rows.append(dict(id=pk, uuid=uid, paired=pk in paired, fingerprint=fingerprint(row)))
    if len({r["uuid"] for r in rows}) != len(rows):
        raise CommandError("Повтор UUID в назначениях.")
    return dict(format=FORMAT, side=side, local_snapshot=plan["local_snapshot"],
                server_snapshot=plan["server_snapshot"], rows=rows)


class Command(BaseCommand):
    help = "Перепроверить план и подготовить два файла назначений UUID без подключения к БД."
    requires_system_checks = []

    def add_arguments(self, parser):
        for name in ("local", "server", "decisions", "plan", "fields", "output"):
            parser.add_argument("--" + name, required=name != "fields", type=Path)

    def handle(self, *args, **opts):
        plan, left, right = preview(read_snapshot(opts["local"]), read_snapshot(opts["server"]), opts["decisions"])
        if digest(load(opts["plan"])) != digest(plan):
            raise CommandError("План изменён. Повторите шаг 264.")
        if not audit(plan, left, right, choices_for(plan, opts["fields"]))["ready"]:
            raise CommandError("Остались конфликты. Проверьте отчёт шага 265.")
        local = assignments(plan, left, "local")
        server = assignments(plan, right, "server")
        common = {r["uuid"] for r in local["rows"]} & {r["uuid"] for r in server["rows"]}
        if common != {p["uuid"] for p in plan["pairs"]}:
            raise CommandError("Совпадение UUID вне подтверждённых пар.")
        try:
            opts["output"].mkdir()
            for data in (local, server):
                path = opts["output"] / (data["side"] + ".json")
                path.write_text(json.dumps(data, indent=2), encoding="utf-8")
                self.stdout.write(f"{path}  {digest(data)}")
        except OSError as exc:
            raise CommandError(f"Укажите новую папку: {exc}") from exc

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.products.coin_sync import make_packages, review
from .compare_coin_changes import SIDES, reconcile
from .compare_coin_collections import read_snapshot
from .check_coin_merge import load
from .prepare_coin_uuids import digest


class Command(BaseCommand):
    help = "Подготовить согласованные пакеты для двух установок без доступа к БД."
    requires_system_checks = []

    def add_arguments(self, parser):
        for name in (*SIDES, "output", "decisions"):
            parser.add_argument("--" + name.replace("_", "-"), type=Path, required=name != "decisions")
        for side in ("local", "server"):
            parser.add_argument("--" + side + "-user", required=True)

    def handle(self, *args, **opts):
        snapshots = {k: read_snapshot(opts[k]) for k in SIDES}
        report = review(reconcile(snapshots), snapshots)
        decisions = load(opts["decisions"]) if opts["decisions"] else None
        packages = make_packages(report, snapshots, decisions, dict(local=opts["local_user"], server=opts["server_user"]))
        try:
            opts["output"].mkdir(mode=0o700)
            for side, data in packages.items():
                with (opts["output"] / (side + ".json")).open("x", encoding="utf-8") as file:
                    json.dump(data, file, ensure_ascii=False, indent=2)
                self.stdout.write(f"{side}: обновить {len(data['updates'])}, добавить {len(data['incoming'])}, "
                                  f"отложено {len(data['deferred'])}. Код: {digest(data)}")
        except OSError as exc:
            raise CommandError(f"Укажите новую папку: {exc}") from exc

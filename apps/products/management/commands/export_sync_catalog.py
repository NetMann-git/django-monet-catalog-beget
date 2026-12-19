"""Read-only catalogue export. Can also run from outside the site directory."""
import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError


def catalog_rows():
    from apps.products.coin_collection import ISSUE_PERIOD
    from apps.products.models import CoinIssue
    from apps.products.management.commands.export_coin_collection import issue_snapshot

    rows = CoinIssue.objects.select_related(ISSUE_PERIOD + "__country").order_by("pk")
    for issue in rows.iterator(chunk_size=500):
        yield {"id": issue.pk, "issue": issue_snapshot(issue)}


class Command(BaseCommand):
    help = "Выгрузить описания выпусков каталога без данных коллекционеров."
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("--output", type=Path, required=True)

    def handle(self, *args, **opts):
        from django.core.serializers.json import DjangoJSONEncoder
        from django.utils import timezone

        data = dict(format="mooneta-catalog-v1", created_at=timezone.now(), issues=list(catalog_rows()))
        try:
            with opts["output"].open("x", encoding="utf-8") as file:
                json.dump(data, file, cls=DjangoJSONEncoder, ensure_ascii=False)
        except OSError as error:
            raise CommandError(f"Укажите новый файл: {error}") from error
        self.stdout.write(f"Выпусков: {len(data['issues'])}. Файл: {opts['output']}")


if __name__ == "__main__":
    import os
    import sys
    import django

    if not Path("manage.py").is_file():
        raise SystemExit("Запустите из папки с manage.py.")
    sys.path.insert(0, str(Path.cwd()))
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.prod"
    django.setup()
    Command().run_from_argv([sys.argv[0], "export_sync_catalog", *sys.argv[1:]])

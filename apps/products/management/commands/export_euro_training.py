import json
from pathlib import Path
from zipfile import ZipFile

from django.core.management.base import BaseCommand, CommandError
from ...models import EuroTrainingPhoto


class Command(BaseCommand):
    help = "Выгрузить только проверенные снимки евро для локального обучения"

    def add_arguments(self, parser):
        parser.add_argument("--output", required=True)

    def handle(self, **options):
        dest = Path(options["output"]).expanduser()
        rows = EuroTrainingPhoto.objects.filter(approved=True).select_related(
            "coin__denomination__currency_system__period__country").order_by("pk")
        if not rows.exists():
            raise CommandError("Пока нет одобренных фотографий.")
        labels = []
        try:
            with ZipFile(dest, 'x') as out:
                for photo in rows.iterator(chunk_size=10):
                    coin = photo.coin
                    path = f"photos/{photo.pk}.jpg"
                    out.writestr(path, bytes(photo.jpeg))
                    labels.append(dict(file=path, coin_type=coin.pk, country=coin.denomination.currency_system.period.country.slug,
                                       denomination=coin.denomination.name, title=coin.title, category=coin.category,
                                       catalog_number=coin.catalog_number, source=coin.source_url,
                                       consent=photo.consent, received=photo.received.isoformat()))
                out.writestr("labels.json", json.dumps(labels, ensure_ascii=False, indent=2))
        except OSError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(f"Одобренных фото: {len(labels)}. Архив: {dest}")

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q

from apps.products.models import Period


class Command(BaseCommand):
    help = "Загрузить проверенные денежные системы и номиналы uCoin."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Сохранить записи в базе.")

    @transaction.atomic
    def handle(self, *args, **options):
        source = Path(__file__).resolve().parents[2] / "fixtures" / "ucoin_denominations.json"
        data = json.loads(source.read_text(encoding="utf-8"))
        apply = options["apply"]
        currencies = denominations = 0

        for row in data:
            period = Period.objects.select_for_update().filter(
                country__slug=row["country_slug"], slug=row["period_slug"],
            ).first()
            if period is None:
                raise CommandError(
                    f"Период {row['country_slug']}/{row['period_slug']} отсутствует. "
                    "Сначала выполните импорт географии uCoin."
                )
            currency_data = row["currency"]
            currency = self.find_existing(period.currency_systems, currency_data)
            if currency is None:
                currencies += 1
                if apply:
                    currency = period.currency_systems.create(**currency_data)

            for item in row["denominations"]:
                if currency is not None and self.find_existing(currency.denominations, item):
                    continue
                denominations += 1
                if apply:
                    currency.denominations.create(slug=item["slug"], name=item["name"])

        label = "Добавлено" if apply else "Будет добавлено"
        self.stdout.write(f"{label}: денежных систем — {currencies}, номиналов — {denominations}")

    @staticmethod
    def find_existing(manager, row):
        matches = list(manager.filter(Q(slug=row["slug"]) | Q(name=row["name"]))[:2])
        if len(matches) > 1 or (matches and matches[0].name != row["name"]):
            raise CommandError(f"Конфликт имён или кодов для записи «{row['name']}».")
        return matches[0] if matches else None

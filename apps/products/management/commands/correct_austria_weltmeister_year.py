from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.products.models import CoinIssue, CoinType

SOURCE = "https://www.evi.gv.at/b/pi/bl6-985"
DESCRIPTION = "Выпущена 16 октября 2024 года к чемпионату мира по горнолыжному спорту 2025 года."


class Command(BaseCommand):
    help = "Исправляет год выпуска медного и серебряного вариантов монеты «Мы — чемпионы»."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Сохранить изменения.")

    @transaction.atomic
    def handle(self, *args, **options):
        for number in ("UC# 394", "UC# 395"):
            coins = CoinType.objects.select_for_update().filter(
                denomination__currency_system__period__country__slug="austria",
                denomination__currency_system__period__slug="ucoin-311",
                denomination__currency_system__slug="euro",
                denomination__slug="5-euro",
                category=CoinType.Category.COLLECTOR,
                catalog_number=number,
            )
            try:
                coin = coins.get()
                issue = coin.issues.select_for_update().get(
                    year__in=(2024, 2025), mint="", variety="",
                )
            except (CoinType.DoesNotExist, CoinType.MultipleObjectsReturned,
                    CoinIssue.DoesNotExist, CoinIssue.MultipleObjectsReturned) as exc:
                raise CommandError(f"{number}: ожидается один тип и один выпуск 2024 или 2025 года.") from exc

            issue_fields = {}
            if issue.year == 2025:
                issue_fields["year"] = 2024
                if issue.title == "5 евро · 2025":
                    issue_fields["title"] = "5 евро · 2024"

            coin_fields = {}
            if coin.issue_range in ("", "2025"):
                coin_fields["issue_range"] = "2024"
            if not coin.description:
                coin_fields["description"] = DESCRIPTION
            if (not coin.source_url) or coin.source_url.startswith("https://ru.ucoin.net/catalog/?"):
                coin_fields["source_url"] = SOURCE

            if options["apply"]:
                for obj, updates in ((issue, issue_fields), (coin, coin_fields)):
                    if updates:
                        for field, value in updates.items():
                            setattr(obj, field, value)
                        obj.save(update_fields=updates.keys())
            self.stdout.write(f"{number}: 2024, " + ("обновление" if issue_fields or coin_fields else "без изменений"))

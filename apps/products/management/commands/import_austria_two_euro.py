from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.products.models import CoinIssue, CoinType, Denomination


# The source lists only these years. None marks a year without a numeric UNC mintage.
TYPE_ROWS = (
    (
        "KM# 3089", "2 евро · Берта фон Зутнер · 2002–2006",
        CoinType.Category.REGULAR, "2002-2006", 18,
        "На общей стороне изображена карта стран Евросоюза.",
        {2002: 196_400_000, 2003: 4_700_000, 2004: 2_500_000, 2006: 2_300_000},
    ),
    (
        "KM# 3143", "2 евро · Берта фон Зутнер · 2008–2026",
        CoinType.Category.REGULAR, "2008-2026", 374,
        "На общей стороне изображена карта Европы.",
        {
            2008: 2_600_000, 2010: 17_000_000, 2011: 27_700_000, 2012: 21_200_000,
            2013: 10_100_000, 2014: 20_100_000, 2015: 12_300_000, 2017: 17_700_000,
            2019: 15_800_000, 2020: 12_700_000, 2021: 9_900_000, 2022: 9_100_000,
            2023: 38_300_000, 2024: 25_500_000, 2025: None, 2026: None,
        },
    ),
    (
        "KM# 3150", "2 евро · 50-летие Римского договора · 2007",
        CoinType.Category.COMMEMORATIVE, "2007", 1047,
        "На национальной стороне изображён Римский договор на фоне площади Капитолия.",
        {2007: 8_905_000},
    ),
)


class Command(BaseCommand):
    help = "Добавить три проверенных австрийских типа 2 евро. Без --apply показывает план."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Записать данные в базу.")

    @transaction.atomic
    def handle(self, *args, **options):
        apply = options["apply"]
        denominations = Denomination.objects.all()
        if apply:
            denominations = denominations.select_for_update()
        try:
            denomination = denominations.get(
                currency_system__period__country__slug="austria",
                currency_system__period__slug="ucoin-311",
                currency_system__slug="euro",
                slug="2-euro",
            )
        except Denomination.DoesNotExist as error:
            raise CommandError("Сначала загрузите номинал 2 евро из шага 13.") from error

        new_types = new_issues = 0
        for number, title, category, url_years, source_id, description, issues in TYPE_ROWS:
            try:
                coin_type = CoinType.objects.get(denomination=denomination, catalog_number=number)
            except CoinType.MultipleObjectsReturned as error:
                raise CommandError(f"В базе несколько типов {number} для 2 евро Австрии.") from error
            except CoinType.DoesNotExist:
                coin_type = None
                new_types += 1
                if apply:
                    coin_type = CoinType.objects.create(
                        denomination=denomination, catalog_number=number, title=title,
                        category=category, description=description, metal="Биметалл",
                        weight_g=Decimal("8.5"), diameter_mm=Decimal("25.75"),
                        thickness_mm=Decimal("2.2"), shape="Круг", edge="Ребристый с надписью",
                        source_url=f"https://ru.ucoin.net/coin/austria-2-euro-{url_years}/?tid={source_id}",
                    )

            existing_years = (
                set(coin_type.issues.filter(variety="").values_list("year", flat=True))
                if coin_type else set()
            )
            for year in issues.keys() - existing_years:
                new_issues += 1
                if apply:
                    CoinIssue.objects.create(
                        coin_type=coin_type, title=f"2 евро · {year}", issuer="Австрия",
                        denomination=denomination.name, catalog_number=number, year=year,
                        mintage=issues[year], mint="Вена" if source_id == 1047 else "",
                    )
        action = "Добавлено" if apply else "Будет добавлено"
        self.stdout.write(f"{action} типов: {new_types}, годовых выпусков: {new_issues}.")

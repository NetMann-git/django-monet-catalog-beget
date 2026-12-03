from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.products.management.commands.import_austria_two_euro import TYPE_ROWS
from apps.products.models import CoinType

# BU and Proof, in source order. A dash in the source is stored as NULL.
MINTAGES = {
    "KM# 3089": {
        2006: (100_000, 20_000), 2004: (100_000, 20_000),
        2003: (125_000, 25_000), 2002: (100_000, 10_000),
    },
    "KM# 3143": {
        2026: (50_000, None), 2025: (50_000, None), 2024: (100_000, None),
        2023: (50_000, 10_000), 2022: (50_000, 10_000), 2021: (50_000, 10_000),
        2020: (50_000, 10_000), 2019: (50_000, 10_000), 2017: (50_000, 10_000),
        2015: (50_000, 10_000), 2014: (52_500, 10_000), 2013: (50_000, 10_000),
        2012: (None, None), 2011: (50_000, 15_000), 2010: (50_000, 15_000),
        2008: (50_000, 15_000),
    },
    "KM# 3150": {2007: (75_000, 20_000)},
}


class Command(BaseCommand):
    help = "Дополнить три карточки Австрии 2 евро характеристиками и разбивкой тиража."

    @transaction.atomic
    def handle(self, *args, **options):
        call_command("import_austria_two_euro", apply=True, stdout=self.stdout)
        for number, _, _, years, source_id, description, unc_by_year in TYPE_ROWS:
            coin = CoinType.objects.get(
                denomination__currency_system__period__country__slug="austria",
                denomination__currency_system__period__slug="ucoin-311",
                denomination__currency_system__slug="euro",
                denomination__slug="2-euro",
                catalog_number=number,
            )
            details = {
                "issue_range": years.replace("-", "–"),
                "orientation": "Медальное (0°)",
                "edge_inscription": "2 EURO ★★★ 2 EURO ★★★ 2 EURO ★★★ 2 EURO ★★★",
                "composition": "Центр — никель с покрытием из никелевой латуни. Кольцо — медно-никелевый сплав.",
            }
            if source_id == 1047:
                details.update(
                    obverse_description=description,
                    obverse_legend="2007\n50 JAHRE\nEUROPA\nREPUBLIK ÖSTERREICH\nVERTRAG VON ROM",
                    obverse_designer="Хельмут Андекслингер",
                    reverse_description="Карта Европы без государственных границ на общей стороне.",
                )
            else:
                details.update(
                    obverse_description="Портрет австрийской писательницы и пацифистки Берты фон Зутнер.",
                    obverse_legend="2 EURO",
                    obverse_designer="Йозеф Кайзер",
                    reverse_description=description,
                )
            details.update(
                reverse_legend="2 EURO" if source_id == 18 else "2 EURO\nLL",
                reverse_designer="Люк Люикс",
            )
            updated_fields = []
            for field, value in details.items():
                if not getattr(coin, field):
                    setattr(coin, field, value)
                    updated_fields.append(field)
            if updated_fields:
                coin.save(update_fields=updated_fields)

            for year, unc in unc_by_year.items():
                issues = coin.issues.filter(year=year, variety="")
                try:
                    issue = issues.get()
                except issues.model.MultipleObjectsReturned as error:
                    raise CommandError(f"Несколько выпусков {number} за {year} год.") from error
                bu, proof = MINTAGES[number][year]
                values = {"mintage_unc": unc, "mintage_bu": bu, "mintage_proof": proof}
                if number == "KM# 3143" and year == 2025 and not issue.mintage_note:
                    issue.mintage_note = "Количество неизвестно"
                for field, value in values.items():
                    if getattr(issue, field) is None:
                        setattr(issue, field, value)
                if unc is not None and issue.mintage == unc and issue.mintage_unc == unc:
                    issue.mintage = None
                issue.save(update_fields=[*values, "mintage", "mintage_note"])
        self.stdout.write("Проверены и дополнены три карточки и 21 годовой выпуск.")

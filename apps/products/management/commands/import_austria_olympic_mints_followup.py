from pathlib import Path

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.products.models import CoinType


class Command(BaseCommand):
    help = "Загрузить тиражи KM# 2928 и KM# 2929 по монетным дворам."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Сохранить изменения.")

    @transaction.atomic
    def handle(self, *args, **options):
        for number, year, legacy_bu, proof in (
            ("KM# 2928", 1975, 2640800, 184200),
            ("KM# 2929", 1976, 2627000, 188000),
        ):
            try:
                coin = CoinType.objects.select_for_update().get(
                    denomination__currency_system__period__country__slug="austria",
                    denomination__currency_system__period__slug="ucoin-59",
                    denomination__currency_system__slug="austrian-schilling",
                    denomination__slug="100-schilling",
                    catalog_number=number,
                )
            except (CoinType.DoesNotExist, CoinType.MultipleObjectsReturned) as error:
                raise CommandError(f"Ожидался один тип {number} из шага 40.") from error

            issues = coin.issues.select_for_update().filter(year=year)
            legacy = issues.filter(mint="", variety="")
            original = legacy.filter(
                title=f"100 шиллингов · {year}",
                mintage__isnull=True,
                mintage_unc__isnull=True,
                mintage_bu=legacy_bu,
                mintage_proof=proof,
                mintage_unc_unknown=False,
                mintage_bu_unknown=False,
                mintage_proof_unknown=False,
                mintage_note="",
                metal="",
                weight_g__isnull=True,
                diameter_mm__isnull=True,
                thickness_mm__isnull=True,
                shape="",
                edge="",
                composition="",
                specimens__isnull=True,
            ).first()
            if original and not issues.filter(mint="Вена").exists():
                original.mint = "Вена"
                original.variety = "Герб Вены"
                original.title = f"100 шиллингов · {year} · Вена"
                original.mintage_bu = None
                original.save(update_fields=["mint", "variety", "title", "mintage_bu"])
                self.stdout.write(f"{number}: уточнена исходная строка Вены.")
            elif legacy.exists():
                self.stdout.write(f"{number}: сохранена строка без двора.")

        package = Path(__file__).resolve().parents[2] / "data" / "austria-olympic-mints-2928-2929.json"
        call_command("import_coin_catalog", str(package), apply=True, stdout=self.stdout)
        if not options["apply"]:
            transaction.set_rollback(True)
            self.stdout.write("Предварительный просмотр. Изменения отменены.")

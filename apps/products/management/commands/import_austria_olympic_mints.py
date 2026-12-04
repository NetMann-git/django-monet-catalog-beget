from pathlib import Path

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.products.models import CoinType


class Command(BaseCommand):
    help = "Загрузить выпуски KM# 2927 по монетным дворам Вены и Халля."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Сохранить изменения.")

    @transaction.atomic
    def handle(self, *args, **options):
        apply = options["apply"]
        try:
            coin = CoinType.objects.select_for_update().get(
                denomination__currency_system__period__country__slug="austria",
                denomination__currency_system__period__slug="ucoin-59",
                denomination__currency_system__slug="austrian-schilling",
                denomination__slug="100-schilling",
                catalog_number="KM# 2927",
            )
        except (CoinType.DoesNotExist, CoinType.MultipleObjectsReturned) as error:
            raise CommandError("Ожидался один тип KM# 2927 из шага 40.") from error

        issues = coin.issues.select_for_update().filter(year=1975)
        legacy = issues.filter(mint="", variety="")
        placeholder = legacy.filter(
            title="100 шиллингов · 1975",
            mintage__isnull=True,
            mintage_unc__isnull=True,
            mintage_bu__isnull=True,
            mintage_proof__isnull=True,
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
        if placeholder and not issues.filter(mint="Вена", variety="Герб Вены").exists():
            self.stdout.write("Исходная пустая строка будет уточнена как выпуск Вены.")
            placeholder.mint = "Вена"
            placeholder.variety = "Герб Вены"
            placeholder.title = "100 шиллингов · 1975 · Вена"
            placeholder.save(update_fields=["mint", "variety", "title"])
        elif legacy.exists():
            self.stdout.write("Запись без двора сохранена.")

        package = Path(__file__).resolve().parents[2] / "data" / "austria-olympic-mints-2927.json"
        call_command("import_coin_catalog", str(package), apply=True, stdout=self.stdout)
        if not apply:
            transaction.set_rollback(True)
            self.stdout.write("Предварительный просмотр. Изменения отменены.")

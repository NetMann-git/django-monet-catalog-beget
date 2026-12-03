import csv
from collections import Counter
from pathlib import Path

from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand
from django.urls import reverse

from apps.products.coin_photos import coin_photos, media_photo_path
from apps.products.models import CoinType

GRADES = ("mintage_unc", "mintage_bu", "mintage_proof")


class Command(BaseCommand):
    help = "Проверяет заполненность коллекционных типов австрийского евро."

    def add_arguments(self, parser):
        parser.add_argument("--csv", type=Path, help="Сохранить подробности по всем карточкам.")

    def handle(self, *args, **options):
        coins = (
            CoinType.objects.filter(
                category=CoinType.Category.COLLECTOR,
                denomination__currency_system__period__country__slug="austria",
                denomination__currency_system__period__slug="ucoin-311",
                denomination__currency_system__slug="euro",
            )
            .select_related("denomination__currency_system__period__country")
            .prefetch_related("issues")
            .order_by("denomination__slug", "catalog_number", "pk")
        )
        reports = []
        totals = Counter()
        for coin in coins:
            period = coin.denomination.currency_system.period
            photos = {photo["side"] for photo in coin_photos(coin, period)}
            sides = {}
            for side in ("obverse", "reverse"):
                uploaded = getattr(coin, f"{side}_image")
                if side not in photos:
                    status = "нет изображения"
                elif uploaded:
                    status = "есть" if uploaded.storage.exists(uploaded.name) else "нет файла"
                else:
                    path = media_photo_path(coin.catalog_photos[side]["path"])
                    status = "есть" if default_storage.exists(path) else "нет файла"
                sides[side] = status
                if status != "есть":
                    totals[f"{side}: {status}"] += 1
            issues = list(coin.issues.all())
            dated = [issue for issue in issues if issue.year is not None]
            no_mintage = [
                str(issue.year or "год неизвестен") for issue in issues
                if all(getattr(issue, field) is None for field in (*GRADES, "mintage"))
            ]
            total_only = [
                str(issue.year or "год неизвестен") for issue in issues
                if issue.mintage is not None and all(getattr(issue, field) is None for field in GRADES)
            ]
            totals["Типы"] += 1
            totals["Выпуски"] += len(issues)
            totals["Без выпуска с годом"] += not dated
            totals["Без тиража хотя бы одного выпуска"] += bool(no_mintage)
            totals["С общим тиражом без разбивки"] += bool(total_only)
            totals["Без источника типа"] += not coin.source_url.strip()
            reports.append([
                coin.catalog_number, coin.title, coin.issue_range,
                reverse("coin_type", args=[coin.pk]), sides["obverse"], sides["reverse"],
                ", ".join(sorted({str(issue.year) for issue in dated})),
                ", ".join(no_mintage), ", ".join(total_only), coin.source_url,
            ])
        for label, count in totals.items():
            self.stdout.write(f"{label}: {count}")
        if options["csv"]:
            with options["csv"].open("w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.writer(stream, delimiter=";")
                writer.writerow([
                    "Номер", "Монета", "Годы типа", "Карточка", "Аверс", "Реверс",
                    "Годовые выпуски", "Выпуски без числового тиража",
                    "Выпуски только с общим тиражом", "Источник типа",
                ])
                writer.writerows(reports)

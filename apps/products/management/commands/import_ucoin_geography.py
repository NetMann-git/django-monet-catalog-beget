import json
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.products.models import Continent, Country, Period


class Command(BaseCommand):
    help = "Загрузить страны и периоды из снимка справочника uCoin."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Сохранить записи в базе.")

    @transaction.atomic
    def handle(self, *args, **options):
        source = Path(__file__).resolve().parents[2] / "fixtures" / "ucoin_geography.json"
        data = json.loads(source.read_text(encoding="utf-8"))
        apply = options["apply"]
        counts = {"групп": 0, "стран": 0, "периодов": 0}

        groups = {group.slug: group for group in Continent.objects.all()}
        countries = {country.slug: country for country in Country.objects.all()}
        periods = {
            (period.country_id, period.slug): period
            for period in Period.objects.all()
        }
        updates = []
        names = {
            (period.country_id, period.name.strip().casefold())
            for period in periods.values()
        }
        for order, (name, slug) in enumerate(data["groups"].items(), start=1):
            if slug not in groups:
                counts["групп"] += 1
                if apply:
                    groups[slug] = Continent.objects.create(name=name, slug=slug, sort_order=order)

        for row in data["countries"]:
            country = countries.get(row["slug"])
            if country is None:
                counts["стран"] += 1
                if apply:
                    country = Country.objects.create(
                        slug=row["slug"], name=row["name"], continent=groups[row["group"]],
                    )
            pending = []
            for entry in row["periods"]:
                slug = f"ucoin-{entry['id']}"
                name = entry["name"]
                existing = periods.get((country.pk, slug)) if country else None
                if existing:
                    changed = False
                    if not existing.catalog_years and entry["years"]:
                        existing.catalog_years = entry["years"]
                        changed = True
                    if not existing.source_url and entry["url"]:
                        existing.source_url = entry["url"]
                        changed = True
                    if changed:
                        updates.append(existing)
                    continue
                if country and (country.pk, name.strip().casefold()) in names:
                    continue
                counts["периодов"] += 1
                if apply:
                    pending.append(Period(
                        country=country, slug=slug, name=name,
                        catalog_years=entry["years"], source_url=entry["url"],
                    ))
            if pending:
                Period.objects.bulk_create(pending)
        if apply and updates:
            Period.objects.bulk_update(updates, ["catalog_years", "source_url"], batch_size=250)
        label = "Обновлено" if apply else "Будет обновлено"
        self.stdout.write(f"{label} периодов: {len(updates)}")
        mode = "Добавлено" if apply else "Будет добавлено"
        self.stdout.write(f"{mode}: " + ", ".join(f"{key} — {value}" for key, value in counts.items()))

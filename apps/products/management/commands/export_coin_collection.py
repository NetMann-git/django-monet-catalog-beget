import json
from pathlib import Path
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.core.serializers.json import DjangoJSONEncoder
from django.core.paginator import Paginator
from django.utils import timezone

from apps.products.coin_collection import ISSUE_PERIOD, attach_specimen_previews
from apps.products.models import CoinSpecimen


SPECIMEN_FIELDS = (
    "condition", "finish", "storage_location", "intent", "purchase_date", "purchase_price",
    "purchase_currency", "source", "notes", "estimated_value", "sold_on", "sale_price",
    "sale_currency", "exchanged_on", "cancelled_receipt", "created_at", "updated_at",
)


def issue_snapshot(issue):
    snapshot = {
        "title": issue.title, "issuer": issue.issuer, "denomination": issue.denomination,
        "year": issue.year, "mint": issue.mint, "variety": issue.variety,
        "catalog_number": issue.catalog_number,
    }
    coin_type = issue.coin_type
    if coin_type:
        denomination = coin_type.denomination
        system = denomination.currency_system
        snapshot.update(
            country=system.period.country.slug, period=system.period.slug,
            system=system.slug, denomination_slug=denomination.slug, category=coin_type.category,
            type_title=coin_type.title, type_number=coin_type.catalog_number,
        )
    return snapshot


def export_rows(specimens):
    fields = SPECIMEN_FIELDS

    specimens = specimens.select_related(
        "issue__" + ISSUE_PERIOD + "__country",
    ).order_by("pk")

    for page in Paginator(specimens, 200):
        attach_specimen_previews(page.object_list)
        for specimen in page:
            values = {name: getattr(specimen, name) for name in fields}
            yield {
                "id": specimen.pk, "sync_uuid": specimen.sync_uuid, "issue": issue_snapshot(specimen.issue), "values": values,
                "photos": [side for side, _ in specimen.preview_sides],
            }


class Command(BaseCommand):
    help = "Выгрузить экземпляры одного пользователя для сверки без записи в базу."

    def add_arguments(self, parser):
        parser.add_argument("--username", required=True)
        parser.add_argument("--output", required=True, type=Path)

    def handle(self, *args, **options):
        user = get_user_model().objects.filter(username=options["username"]).first()
        if user is None:
            raise CommandError("Пользователь не найден.")
        records = list(export_rows(CoinSpecimen.objects.filter(owner=user)))
        snapshot = {
            "format": "mooneta-specimen-snapshot-v1", "snapshot_id": str(uuid4()),
            "created_at": timezone.now(), "specimens": records,
        }
        try:
            with options["output"].open("x", encoding="utf-8") as file:
                json.dump(snapshot, file, cls=DjangoJSONEncoder, ensure_ascii=False, indent=2)
                file.write("\n")
        except OSError as error:
            raise CommandError(str(error)) from error
        self.stdout.write(f"Экземпляров в выгрузке: {len(records)}.")

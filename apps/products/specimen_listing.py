"""Prepare a shop listing from a private collection specimen."""

import logging
from io import BytesIO
from uuid import uuid4

from django.core.files.base import ContentFile
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from PIL import Image, ImageOps

from apps.users.constants import ROLE_ADMIN, ROLE_MANAGER

from .manager_slugs import unique_slug
from .models import AttributeType, AttributeValue, CoinSpecimen, CoinSpecimenPhoto, Product, ProductAttribute, ProductGalleryImage

logger = logging.getLogger(__name__)


def can_list_specimen(user):
    profile = getattr(user, "profile", None)
    return user.is_superuser or getattr(profile, "role", None) in (ROLE_MANAGER, ROLE_ADMIN)


def _copy_specimen_attributes(listing, specimen):
    issue = specimen.issue
    coin_type = issue.coin_type
    values = {
        "coin_country": issue.issuer,
        "coin_denomination": issue.denomination,
        "coin_year": str(issue.year) if issue.year else "",
        "coin_metal": issue.metal or (coin_type.metal if coin_type else ""),
        "coin_grade": specimen.get_condition_display(),
    }
    if coin_type:
        denomination = coin_type.denomination
        values["coin_country"] = denomination.currency_system.period.country.name
        values["coin_denomination"] = denomination.name
    types = AttributeType.objects.in_bulk(values, field_name="slug")
    for slug, raw in values.items():
        if not raw:
            continue
        kind = types[slug]
        value, _ = AttributeValue.objects.get_or_create(attribute_type=kind, value=raw)
        ProductAttribute.objects.create(product=listing, attribute_type=kind, attribute_value=value)


def _photo_content(photo):
    """Render a separate copy with orientation applied and metadata removed."""
    with Image.open(BytesIO(photo.image), formats=["JPEG", "PNG", "WEBP"]) as original:
        image = ImageOps.exif_transpose(original).convert("RGB")
        image.info.clear()
        buffer = BytesIO()
        image.save(buffer, format="JPEG", quality=95, subsampling=0)
    return ContentFile(buffer.getvalue(), name=f"{photo.side}-{uuid4().hex}.jpg")


def create_specimen_listing(owner, pk):
    written_images = []
    try:
        with transaction.atomic():
            specimen = get_object_or_404(
                CoinSpecimen.objects.select_for_update(), pk=pk, owner=owner, sold_on__isnull=True,
            )
            if specimen.exchanged_on or specimen.cancelled_receipt:
                raise Http404
            listing = Product.objects.filter(source_specimen=specimen).first()
            if listing is not None:
                return listing, False

            issue = specimen.issue
            title = issue.title.strip() or f"Монета №{specimen.pk}"
            slug = unique_slug(Product, f"Экземпляр {specimen.pk}")
            public_details = (
                ("Монетный двор", issue.mint),
                ("Разновидность", issue.variety),
                ("Качество чеканки", specimen.get_finish_display()),
            )
            listing = Product.objects.create(
                source_specimen=specimen, title=title, slug=slug, price=0, is_active=False,
                description="\n".join(f"{label} — {value}" for label, value in public_details if value),
            )
            _copy_specimen_attributes(listing, specimen)

            photos = {photo.side: photo for photo in specimen.photos.all()}
            for position, (side, label) in enumerate(CoinSpecimenPhoto.Side.choices):
                if side not in photos:
                    continue
                gallery_image = ProductGalleryImage(product=listing, alt=label, sort_order=position)
                content = _photo_content(photos[side])
                gallery_image.image.save(content.name, content, save=False)
                written_images.append(gallery_image.image)
                gallery_image.save()

            return listing, True
    except Exception:
        for image in written_images:
            try:
                image.storage.delete(image.name)
            except OSError:
                logger.exception("Could not remove a rolled-back listing photo")
        raise

"""Transitions for a coin selected through a shop inquiry."""

from django.db import transaction

from apps.appointments.models import CallbackRequest

from .cache import CatalogCache
from .constants import AVAILABILITY_IN_STOCK, AVAILABILITY_RESERVED, AVAILABILITY_SOLD, SHOP_CONTACT_STATUSES
from .models import Product


ACTIONS = {
    "reserve": "Забронировать",
    "release": "Снять бронь",
    "sell": "Отметить проданной",
}


def sale_actions(inquiry):
    product = inquiry.product
    if not product or not product.is_active:
        return ()
    if product.availability_status == AVAILABILITY_RESERVED:
        if product.shop_buyer_inquiry_id != inquiry.pk:
            return ()
        if inquiry.status == CallbackRequest.STATUS_CANCELLED:
            return ("release",)
        return ("release", "sell")
    if product.accepts_shop_inquiries and inquiry.status != CallbackRequest.STATUS_CANCELLED:
        return ("reserve", "sell")
    return ()


def apply_sale_action(inquiry, action):
    """Update only if the listing still matches the state used for this action."""
    if action not in sale_actions(inquiry):
        return False

    product = inquiry.product
    previous = product.availability_status
    if action == "reserve":
        changes = {
            "availability_status": AVAILABILITY_RESERVED,
            "shop_buyer_inquiry_id": inquiry.pk,
            "shop_reserved_from": previous,
        }
    elif action == "release":
        restored = product.shop_reserved_from
        changes = {
            "availability_status": restored if restored in SHOP_CONTACT_STATUSES else AVAILABILITY_IN_STOCK,
            "shop_buyer_inquiry_id": None,
            "shop_reserved_from": "",
        }
    else:
        changes = {
            "availability_status": AVAILABILITY_SOLD,
            "shop_buyer_inquiry_id": inquiry.pk,
            "shop_reserved_from": "",
        }

    updated = Product.objects.filter(
        pk=product.pk,
        is_active=True,
        availability_status=previous,
        shop_buyer_inquiry_id=product.shop_buyer_inquiry_id,
        shop_reserved_from=product.shop_reserved_from,
    ).update(**changes)
    if updated:
        CatalogCache.clear_catalog()
        transaction.on_commit(CatalogCache.clear_catalog)
    return bool(updated)

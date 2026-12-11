from django.apps import apps
from django.contrib import admin


def remove_legacy_admin_sections():
    # Keep migration dependencies and old data accessible through Django's ORM.
    labels = ("home", "appointments", "size_helper", "wishlist", "reviews",
              "recommendations", "calculator")
    legacy_models = [model for label in labels for model in apps.get_app_config(label).get_models()]
    legacy_models.extend(
        apps.get_model("products", name) for name in (
            "Brand", "AttributeType", "Badge", "Category", "Product", "CarModel",
            "EquipmentGroup", "EquipmentOption", "VehicleImportSource",
        )
    )
    for model in legacy_models:
        if admin.site.is_registered(model):
            admin.site.unregister(model)

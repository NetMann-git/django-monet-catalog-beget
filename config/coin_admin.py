from django.apps import apps
from django.contrib import admin


def remove_legacy_admin_sections():
    # Keep migration dependencies and old data accessible through Django's ORM.
    labels = ("home", "appointments", "size_helper", "calculator")
    legacy_models = [model for label in labels for model in apps.get_app_config(label).get_models()]
    for model in legacy_models:
        if admin.site.is_registered(model):
            admin.site.unregister(model)

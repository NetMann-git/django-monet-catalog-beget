# config/urls.py

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.shortcuts import redirect
from django.templatetags.static import static as static_url
from django.urls import include, path, register_converter
from .period_urls import PeriodConverter, legacy_period

from apps.home.coin_home import coin_home
from apps.products import coin_collection, coin_directory
from apps.products import coin_helpers
from apps.products import euro_training
from apps.products.euro_finder import finder as euro_finder
from apps.products import helper_orders
from apps.products import coin_guides
from apps.products import coin_questions
from apps.products.coin_sync_ui import synchronize
from apps.products.coin_sync_api import endpoint as collection_sync_endpoint
from .coin_admin import remove_legacy_admin_sections

remove_legacy_admin_sections()

def favicon(request):
    return redirect(static_url("icons/favicon.ico"))


register_converter(PeriodConverter, "coinperiod")

urlpatterns = [
    path('api/v1/collection/sync/', collection_sync_endpoint, name='collection_sync_api'),
    path('favicon.ico', favicon, name='favicon'),
    path('admin/', admin.site.urls),
    path('', coin_home, name='home'),
    path('coins/', coin_directory.index, name='coin_directory'),
    path('coins/euro-finder/', euro_finder, name='euro_finder'),
    path('coins/euro-finder/training/<int:pk>/', euro_training.submit, name='euro_training_submit'),
    path('coins/search/', coin_directory.search, name='coin_search'),
    path('coins/type/<int:pk>/details/', coin_directory.type_detail, name='coin_type'),
    path('coins/collection/', coin_collection.index, name='coin_collection'),
    path('coins/collection/helpers/', coin_helpers.manage, name='coin_helpers'),
    path('coins/collection/helpers/reserved/', helper_orders.report, name='coin_helper_report'),
    path('coins/collection/helpers/questions/', coin_questions.inbox, name='coin_questions'),
    path('coins/collection/helpers/<int:pk>/', coin_helpers.manage, name='coin_helper_edit'),
    path('coins/guest/<uuid:code>/', coin_helpers.guest, name='coin_guest'),
    path('coins/collection/sync/', synchronize, name='coin_collection_sync'),
    path('coins/collection/wishes/', coin_collection.wishes, name='coin_collection_wishes'),
    path('coins/collection/wishes/<int:pk>/guide/', coin_guides.edit, name='coin_guide'),
    path('coins/collection/duplicates/', coin_collection.duplicates, name='coin_collection_duplicates'),
    path('coins/collection/presets/', coin_collection.presets, name='coin_collection_presets'),
    path('coins/collection/summary/', coin_collection.summary, name='coin_collection_summary'),
    path('coins/collection/specimens/', coin_collection.inventory, name='coin_collection_inventory'),
    path('coins/collection/exchanges/', coin_collection.exchange_history, name='coin_collection_exchanges'),
    path('coins/collection/exchanges/<int:pk>/', coin_collection.exchange_detail, name='coin_collection_exchange_detail'),
    path('coins/collection/specimen/<int:pk>/exchange/', coin_collection.specimen_exchange, name='coin_collection_specimen_exchange'),
    path('coins/collection/specimens/export.csv', coin_collection.inventory_export, name='coin_collection_inventory_export'),
    path('coins/collection/issue/<int:pk>/', coin_collection.issue_detail, name='coin_collection_issue'),
    path('coins/collection/issue/<int:pk>/add/', coin_collection.quick_add, name='coin_collection_add'),
    path('coins/collection/specimen/<int:pk>/', coin_collection.specimen_detail, name='coin_collection_specimen'),
    path('coins/collection/specimen/<int:pk>/photo/<slug:side>/', coin_collection.specimen_photo, name='coin_collection_specimen_photo'),
    path('coins/<slug:country_slug>/<coinperiod:period_slug>/', coin_directory.period_detail, name='coin_period'),
    path("coins/<slug:country_slug>/ucoin-<slug:number>/", legacy_period),
    path('smart_selects/', include('smart_selects.urls')),
    path('catalog/', include('apps.products.urls')),
    path('search/', include('apps.search.urls')),
    path('wishlist/', include('apps.wishlist.urls')),
    path('reviews/', include('apps.reviews.urls')),
    path('recommendations/', include('apps.recommendations.urls')),
    path('account/', include('apps.users.urls')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)

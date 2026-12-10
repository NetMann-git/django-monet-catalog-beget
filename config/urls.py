# config/urls.py

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from apps.home.coin_home import coin_home
from apps.products import coin_collection, coin_directory
from apps.home.legal_views import public_offer, privacy_policy, personal_data_consent

urlpatterns = [
    path('admin/', admin.site.urls),
    path('smart_selects/', include('smart_selects.urls')),  # ДОБАВИТЬ ЭТУ СТРОКУ
    path('', coin_home, name='home'),
    path('terms/', public_offer, name='public_offer'),
    path('privacy/', privacy_policy, name='privacy_policy'),
    path('consent/', personal_data_consent, name='personal_data_consent'),
    path('coins/', coin_directory.index, name='coin_directory'),
    path('coins/search/', coin_directory.search, name='coin_search'),
    path('coins/type/<int:pk>/details/', coin_directory.type_detail, name='coin_type'),
    path('coins/collection/', coin_collection.index, name='coin_collection'),
    path('coins/collection/wishes/', coin_collection.wishes, name='coin_collection_wishes'),
    path('coins/collection/summary/', coin_collection.summary, name='coin_collection_summary'),
    path('coins/collection/specimens/', coin_collection.inventory, name='coin_collection_inventory'),
    path('coins/collection/specimens/export.csv', coin_collection.inventory_export, name='coin_collection_inventory_export'),
    path('coins/collection/issue/<int:pk>/', coin_collection.issue_detail, name='coin_collection_issue'),
    path('coins/collection/issue/<int:pk>/add/', coin_collection.quick_add, name='coin_collection_add'),
    path('coins/collection/specimen/<int:pk>/', coin_collection.specimen_detail, name='coin_collection_specimen'),
    path('coins/collection/specimen/<int:pk>/photo/<slug:side>/', coin_collection.specimen_photo, name='coin_collection_specimen_photo'),
    path('coins/<slug:country_slug>/<slug:period_slug>/', coin_directory.period_detail, name='coin_period'),
    path('catalog/', include('apps.products.urls')),
    path('wishlist/', include('apps.wishlist.urls')),
    path('reviews/', include('apps.reviews.urls')),
    path('appointments/', include('apps.appointments.urls')),
    path('size-helper/', include('apps.size_helper.urls')),
    path('account/', include('apps.users.urls')),
    path('account/content/', include('apps.home.urls')),
    path('search/', include('apps.search.urls')),
    path('recommendations/', include('apps.recommendations.urls', namespace='recommendations')),
    path('calculator/', include('apps.calculator.urls')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)

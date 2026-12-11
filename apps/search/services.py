# apps/search/services.py

from hashlib import sha256

from django.core.cache import cache
from easy_thumbnails.engine import NoSourceGenerator
from easy_thumbnails.exceptions import EasyThumbnailsError, InvalidImageFormatError
from easy_thumbnails.files import get_thumbnailer
from apps.products.filters import filter_shop_search
from apps.products.models import Product, Category, Badge, ProductAttribute
from apps.products.shop_attributes import COIN_SHOP_ATTRIBUTES
from .models import SearchQuery


class SearchService:
    LIMIT = 8

    @staticmethod
    def _thumbnail_url(product):
        """Use the cover, then the first available gallery photo."""
        candidates = [product.image, *(photo.image for photo in product.gallery.all())]
        for photo in candidates:
            if not photo:
                continue
            try:
                if not photo.storage.exists(photo.name):
                    continue
                try:
                    thumbnail = get_thumbnailer(photo).get_thumbnail({'size': (144, 108)})
                    if thumbnail.storage.exists(thumbnail.name):
                        return thumbnail.url
                except (InvalidImageFormatError, NoSourceGenerator):
                    # A broken cover must not hide search results or usable gallery photos.
                    continue
                except (EasyThumbnailsError, OSError, ValueError):
                    pass
                return photo.url
            except (OSError, ValueError):
                continue
        return None

    @staticmethod
    def search(query):
        """
        Поиск товаров по запросу (для страницы результатов).
        """
        if not query:
            return []
        
        return filter_shop_search(Product.objects.filter(is_active=True), query)

    @staticmethod
    def suggest(query, request=None):
        query_hash = sha256(query.casefold().encode()).hexdigest()
        cache_key = f"search_suggest_coin_shop_v200_{query_hash}"
        results = cache.get(cache_key)
        if results is not None:
            return results

        # Нормализуем запрос (регистронезависимое сравнение)
        q = query.casefold()

        # 1. Монеты по тем же полям, что и на странице каталога.
        products = Product.objects.filter(is_active=True)
        matched_products = (
            filter_shop_search(products, query)
            .select_related('category')
            .prefetch_related('badges', 'gallery')[:SearchService.LIMIT]
        )

        product_results = []
        for product in matched_products:
            product_results.append({
                'type': 'product',
                'id': product.id,
                'title': product.title,
                'price': str(product.price),
                'currency': product.currency,
                'url': product.get_absolute_url(),
                'image': SearchService._thumbnail_url(product),
                'badges': [{'title': b.title, 'slug': b.slug} for b in product.badges.all()],
                'category': product.category.title if product.category else None,
            })

        # 2. Категории – фильтрация в Python
        categories = Category.objects.all()
        matched_categories = []
        for cat in categories:
            if q in (cat.title or "").casefold():
                matched_categories.append(cat)
            if len(matched_categories) >= 3:
                break
        category_results = [
            {'type': 'category', 'title': c.title, 'url': '/catalog/?category=' + str(c.pk)}
            for c in matched_categories
        ]

        # 3. Бейджи – фильтрация в Python
        badges = Badge.objects.all()
        matched_badges = []
        for badge in badges:
            if q in (badge.title or "").casefold():
                matched_badges.append(badge)
            if len(matched_badges) >= 3:
                break
        badge_results = [
            {'type': 'badge', 'title': b.title, 'url': '/catalog/?badge=' + b.slug}
            for b in matched_badges
        ]

        # 4. Характеристики – фильтрация в Python
        attrs = ProductAttribute.objects.filter(
            product__is_active=True, attribute_type__slug__in=COIN_SHOP_ATTRIBUTES,
            attribute_value__isnull=False,
        ).select_related('product', 'attribute_type', 'attribute_value').prefetch_related('product__gallery')
        matched_attrs = []
        seen_products = {result["id"] for result in product_results}
        for attr in attrs:
            product = attr.product
            if attr.product_id in seen_products:
                continue
            if (q in (attr.attribute_type.name or "").casefold() or
                q in (attr.attribute_value.value or "").casefold()):
                matched_attrs.append(attr)
                seen_products.add(attr.product_id)
            if len(matched_attrs) >= 5:
                break

        attribute_results = []
        for attr in matched_attrs:
            product = attr.product
            attribute_results.append({
                'type': 'attribute',
                'id': product.pk,
                'title': f"{attr.attribute_type.name}: {attr.attribute_value.value}",
                'product_title': product.title,
                'url': product.get_absolute_url(),
                'image': SearchService._thumbnail_url(product),
                'price': str(product.price),
                'currency': product.currency,
            })

        # Собираем все результаты
        results = product_results + category_results + badge_results + attribute_results
        results = results[:10]

        if results:
            cache.set(cache_key, results, 30)

        # Сохраняем историю
        if request:
            SearchService.save_query(query, request)

        return results

    @staticmethod
    def get_popular_queries(limit=10):
        from .models import SearchQuery
        from django.db.models import Sum

        return list(
            SearchQuery.objects
            .values('query')
            .annotate(total=Sum('count'))
            .order_by('-total')[:limit]
            .values_list('query', flat=True)
        )

    @staticmethod
    def save_query(query, request):
        if len(query) < 2:
            return
        if request.user.is_authenticated:
            obj, created = SearchQuery.objects.get_or_create(
                query=query,
                user=request.user,
                defaults={'count': 1}
            )
            if not created:
                obj.count += 1
                obj.save()
        else:
            history = request.session.get('search_history', [])
            if query in history:
                history.remove(query)
            history.insert(0, query)
            if len(history) > 10:
                history = history[:10]
            request.session['search_history'] = history
# apps/products/context.py
"""
Контекст-билдеры для страниц товаров и каталога.
"""

from apps.products.filters import CatalogFilter
from apps.products.pagination import CatalogPaginator

from apps.products.repository import CatalogRepository


class CatalogContextBuilder:
    @staticmethod
    def build(request):
        from apps.products.models import Category

        base_products = CatalogRepository.catalog()
        filters = CatalogFilter(request.GET)
        products = filters.apply(base_products)
        categories = Category.objects.filter(
            pk__in=base_products.order_by().values("category_id"),
        ).order_by("title")
        context = filters.context(base_products, categories)
        context.update(CatalogPaginator(products, request).context())

        # 5. Избранное (wishlist)
        if request.user.is_authenticated:
            wishlist_ids = list(request.user.favorites.values_list("product_id", flat=True))
        else:
            wishlist_ids = request.session.get('wishlist', [])
        context["wishlist_ids"] = wishlist_ids

        return context


class ProductContextBuilder:
    @staticmethod
    def build(product_page, request):
        from apps.products.services import ProductService
        context = ProductService.context(product_page)  # содержит similar_products

        # Избранное (wishlist)
        if request.user.is_authenticated:
            wishlist_ids = list(request.user.favorites.values_list("product_id", flat=True))
        else:
            wishlist_ids = request.session.get('wishlist', [])
        context["wishlist_ids"] = wishlist_ids

        return context


class HomeContextBuilder:
    """
    Формирует контекст главной страницы.
    """

    @staticmethod
    def build(request):
        context = {
            "featured_products": CatalogRepository.featured(),
        }
        # Можно также добавить wishlist_ids для главной, если там есть кнопки избранного (пока не нужно)
        return context
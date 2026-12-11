# apps/search/views.py

from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator
from django.template.response import TemplateResponse
from django.http import JsonResponse
from django.views.decorators.cache import cache_page
from django.views.decorators.vary import vary_on_headers

from .services import SearchService


def popular(request):
    """
    Возвращает топ-10 популярных запросов.
    """
    queries = SearchService.get_popular_queries(limit=10)
    return JsonResponse({'popular': queries})


@vary_on_headers('X-Requested-With')
def suggest(request):
    """
    AJAX-эндпоинт для автодополнения поиска.
    Возвращает JSON со списком товаров, категорий, бейджей.
    """
    query = request.GET.get('q', '').strip()[:255]
    if not query or (len(query) < 2 and not query[0].isdecimal()):
        return JsonResponse({'results': []}, status=200)

    # Вызываем сервис
    results = SearchService.suggest(query, request)

    return JsonResponse({
        'query': query,
        'results': results,
    })


def search(request):
    """
    Страница результатов поиска по товарам (без Wagtail).
    """
    search_query = request.GET.get("query", request.GET.get("q", "")).strip()[:255]
    page = request.GET.get("page", 1)

    # Поиск по товарам
    if search_query:
        service = SearchService()
        search_results = service.search(search_query)
    else:
        search_results = []

    # Пагинация
    paginator = Paginator(search_results, 10)
    try:
        search_results = paginator.page(page)
    except PageNotAnInteger:
        search_results = paginator.page(1)
    except EmptyPage:
        search_results = paginator.page(paginator.num_pages)

    return TemplateResponse(
        request,
        "search/search.html",
        {
            "search_query": search_query,
            "search_results": search_results,
        },
    )
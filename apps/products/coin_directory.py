import re
from collections import Counter

from django.core.paginator import Paginator
from django.http import JsonResponse
from django.db.models import Case, Count, F, IntegerField, Max, Min, Q, When
from django.shortcuts import get_object_or_404, render
from django.utils.cache import patch_cache_control, patch_vary_headers

from .coin_collection import attach_type_collection, type_collection_action, with_specimen_controls
from .coin_denominations import denomination_name_order, denomination_value
from .coin_flags import COUNTRY_FLAGS
from .coin_periods import period_order
from . import shared_periods as shared
from .coin_photos import COMBINED_PHOTO_SIDE, coin_face_cover, coin_photos
from .models import CoinIssue, CoinType, Continent, Country, Period


def catalog_period_counts(coins):
    period_field = "denomination__currency_system__period_id"
    return {
        row[period_field]: row["total"]
        for row in coins.values(period_field).annotate(total=Count("pk")).order_by()
    }


def catalog_country_groups(include_counts=False, period_counts=None, filtered=False, coins=None):
    mapping = shared.links()
    cache = {}
    if coins is None:
        coins = CoinType.objects.all()
    continents = list(Continent.objects.all())
    countries = Country.objects.prefetch_related("periods")
    if include_counts and period_counts is None:
        period_counts = catalog_period_counts(CoinType.objects.all())
    grouped = {continent.pk: [] for continent in continents}
    unassigned = []
    ordered = sorted(countries, key=lambda item: (
        item.name.casefold().replace("ё", "е"), item.name.casefold(), item.pk,
    ))
    # The EU is a directory of national euro periods, not a separate issuer.
    euro_periods = [
        period for issuer in ordered if issuer.slug != "eu"
        for period in issuer.periods.all() if period.name == "Европейский союз (Евро)"
    ]
    for country in ordered:
        aliases = mapping.get(country.slug, {})
        periods = {p.slug:p for p in country.periods.all()}
        for slug,link in aliases.items():
            if slug not in periods:
                periods[slug] = link.display(country,slug)
        if country.slug == "eu":
            country.catalog_periods = euro_periods
        else:
            country.catalog_periods = sorted(periods.values(), key=period_order)
        if period_counts is not None:
            for period in country.catalog_periods:
                link = aliases.get(period.slug)
                period.coin_count = (shared.shared_count(link,period_counts,coins,cache)
                                     if link else period_counts.get(period.pk,0))
            if filtered:
                country.catalog_periods = [p for p in country.catalog_periods if p.coin_count]
                if not country.catalog_periods:
                    continue
            country.coin_count = sum(period.coin_count for period in country.catalog_periods)
        country.flag_code = COUNTRY_FLAGS.get(country.slug)
        grouped.get(country.continent_id, unassigned).append(country)

    groups = [
        {"continent": continent, "countries": grouped[continent.pk]}
        for continent in continents if grouped[continent.pk]
    ]
    return groups, unassigned


DIRECTORY_ERAS = (
    ("2000", "С 2000 года", Q(year__gte=2000)),
    ("1950", "1950–1999", Q(year__range=(1950, 1999))),
    ("1900", "1900–1949", Q(year__range=(1900, 1949))),
    ("1800", "1800–1899", Q(year__range=(1800, 1899))),
    ("earlier", "Ранее 1800 года", Q(year__lt=1800)),
)


def directory_filters(params):
    coins = CoinType.objects.all()
    filters = []

    for key, label, field in (
        ("denomination", "Номинал", "denomination__name"),
        ("metal", "Металл", "metal"),
    ):
        requested = set(params.getlist(key))
        options = coins.exclude(**{field: ""}).values(field).annotate(total=Count("pk")).order_by(field)
        choices = [
            {"value": option[field], "label": option[field], "count": option["total"],
             "checked": option[field] in requested}
            for option in options
        ]
        filters.append({"name": key, "label": label, "choices": choices})
    requested_eras = set(params.getlist("era"))
    era_choices = [
        {"value": key, "label": label, "count": None, "checked": key in requested_eras}
        for key, label, _ in DIRECTORY_ERAS
    ]
    filters.insert(0, {"name": "era", "label": "Период выпуска", "choices": era_choices})

    active = False
    for group, field in zip(filters[1:], ("denomination__name", "metal")):
        selected = [choice["value"] for choice in group["choices"] if choice["checked"]]
        if selected:
            active = True
            coins = coins.filter(**{field + "__in": selected})

    era_conditions = Q()
    for key, _, condition in DIRECTORY_ERAS:
        if key in requested_eras:
            era_conditions |= condition
    if era_conditions:
        active = True
        issues = CoinIssue.objects.filter(era_conditions).order_by().values("coin_type_id")
        coins = coins.filter(pk__in=issues)
    return coins, filters, active


def index(request):
    coins, filters, filtered = directory_filters(request.GET)
    period_counts = catalog_period_counts(coins)
    groups, unassigned = catalog_country_groups(period_counts=period_counts, filtered=filtered, coins=coins)
    return render(request, "coins/index.html", {
        "groups": groups,
        "unassigned": unassigned,
        "filters": filters,
        "filtered": filtered,
    })


def denomination_order(denomination, descending):
    value = denomination_value(denomination.name)
    return (
        denomination.currency_system_id, value is None,
        -value if descending and value is not None else value,
        denomination.name.casefold(), denomination.pk,
    )


def matches_coin_query(title, catalog_number, query):
    folded_title = title.casefold().replace("ё", "е")
    folded_query = query.casefold().replace("ё", "е")
    if all(word in folded_title for word in folded_query.split()):
        return True
    number = re.fullmatch(r"(?:km\s*#?\s*|#\s*)?(\d+[a-z]?)", folded_query)
    if number:
        normalized = re.sub(r"[\s#]+", "", catalog_number.casefold())
        return normalized == f"km{number[1]}"
    return folded_query in catalog_number.casefold()


def coin_year_order(coin, descending):
    year = coin.sort_year
    if year is None:
        years = [int(value) for value in re.findall(r"(?<!\d)\d{1,4}(?!\d)", coin.issue_range)]
        if years:
            year = max(years) if descending else min(years)
    return year is None, -(year or 0) if descending else (year or 0), coin.title, coin.pk


def order_coins_by_year(coins, descending):
    aggregate = Max if descending else Min
    return sorted(
        coins.annotate(sort_year=aggregate("issues__year")),
        key=lambda coin: coin_year_order(coin, descending),
    )


def search_denomination_order(coin, descending):
    denomination = coin.denomination
    return (
        denomination.currency_system.name.casefold(),
        *denomination_order(denomination, descending)[1:],
        coin.title,
        coin.pk,
    )


def period_detail(request, country_slug, period_slug):
    link = shared.links(period_slug).get(country_slug,{}).get(period_slug)
    periods = Period.objects.select_related("country__continent").prefetch_related("currency_systems__denominations")
    if link:
        source = get_object_or_404(periods,pk=link.source)
        if link.local:
            period = get_object_or_404(Period.objects.select_related("country__continent"),pk=link.local)
        else:
            country = get_object_or_404(Country.objects.select_related("continent"),slug=country_slug)
            period = link.display(country,period_slug)
    else:
        source = period = get_object_or_404(periods,country__slug=country_slug,slug=period_slug)
    base_types = CoinType.objects.filter(denomination__currency_system__period=source)
    period_issues = CoinIssue.objects.filter(
        coin_type__denomination__currency_system__period=source, year__isnull=False,
    )
    if link and link.window:
        base_types = base_types.filter(link.condition())
        period_issues = period_issues.filter(year__range=link.window)
    coin_types = base_types
    issue_years = list(period_issues.order_by("-year").values_list("year", flat=True).distinct())
    year_options = {str(year): year for year in issue_years}
    year = year_options.get(request.GET.get("year", ""))
    year_from = year_options.get(request.GET.get("year_from", "")) if year is None else year
    year_to = year_options.get(request.GET.get("year_to", "")) if year is None else year
    if year_from is not None and year_to is not None:
        year_from, year_to = sorted((year_from, year_to))
    if year_from is not None or year_to is not None:
        issues = period_issues
        if year_from is not None:
            issues = issues.filter(year__gte=year_from)
        if year_to is not None:
            issues = issues.filter(year__lte=year_to)
        coin_types = coin_types.filter(pk__in=issues.order_by().values("coin_type_id"))

    metals = list(base_types
                  .exclude(metal="").order_by("metal").values_list("metal", flat=True).distinct())
    metal = request.GET.get("metal", "")
    if metal in metals:
        coin_types = coin_types.filter(metal=metal)
    else:
        metal = ""

    query = request.GET.get("q", "").strip()[:100]
    if query:
        matching_ids = [
            pk for pk, title, number in coin_types.values_list("pk", "title", "catalog_number")
            if matches_coin_query(title, number, query)
        ]
        coin_types = coin_types.filter(pk__in=matching_ids)
    counts = dict(
        coin_types.order_by().values_list("category").annotate(total=Count("pk"))
    )
    categories = [
        (code, label) for code, label in CoinType.Category.choices
        if code != CoinType.Category.PATTERN or counts.get(code)
    ]
    if counts.get(""):
        categories.append(("uncategorized", "Без категории"))

    active = request.GET.get("type")
    has_search_filters = bool(query) or year_from is not None or year_to is not None or bool(metal)
    if has_search_filters:
        categories.insert(0, ("all", "Все категории"))
    if active not in dict(categories):
        active = "all" if has_search_filters else CoinType.Category.REGULAR
    sort = request.GET.get("sort", "asc")
    if sort not in {"asc", "desc", "year-asc", "year-desc"}:
        sort = "asc"
    denomination_id = request.GET.get("denomination", "")
    currencies = source.currency_systems.all()
    if link:
        from django.db.models import Prefetch
        from .models import Denomination
        visible = Denomination.objects.filter(pk__in=base_types.order_by().values('denomination_id'))
        currencies = (source.currency_systems.filter(pk__in=visible.order_by().values('currency_system_id'))
                      .prefetch_related(None).prefetch_related(Prefetch('denominations',queryset=visible)))
    denomination_options = [
        denomination for currency in currencies for denomination in currency.denominations.all()
    ]
    denominations_by_id = {str(item.pk): item for item in denomination_options}

    visible_types = coin_types
    if active != "all":
        visible_types = coin_types.filter(category="" if active == "uncategorized" else active)
    if denomination_id in denominations_by_id:
        visible_types = visible_types.filter(denomination_id=denomination_id)

    visible_types = visible_types.select_related("denomination__currency_system")
    if sort in {"year-asc", "year-desc"}:
        visible_types = order_coins_by_year(visible_types, sort == "year-desc")
    elif denomination_options:
        ordered = sorted(denomination_options, key=lambda item: denomination_order(item, sort == "desc"))
        rank = Case(
            *(When(denomination_id=item.pk, then=index) for index, item in enumerate(ordered)),
            default=len(ordered), output_field=IntegerField(),
        )
        visible_types = visible_types.order_by(rank, "title", "pk")

    page = Paginator(visible_types, 6).get_page(
        request.GET.get("page")
    )
    cards = [{"coin": coin, "photos": coin_face_cover(coin, source)} for coin in page]
    page_filters = request.GET.copy()
    page_filters.pop("page", None)
    tab_filters = page_filters.copy()
    tab_filters.pop("type", None)
    reset_search_filters = page_filters.copy()
    reset_search_filters.pop("q", None)

    template = (
        "coins/_period_workspace.html" if request.headers.get("X-Catalog-Mode") == "replace"
        else "coins/period.html"
    )
    response = render(request, template, {
        "period": period,
        "country_flag": COUNTRY_FLAGS.get(period.country.slug),
        "filters": catalog_filters({})[1] if template == "coins/period.html" else [],
        "currencies": currencies,
        "euro_conversion": any(currency.slug == "euro" for currency in currencies)
        or (country_slug, period_slug) == ("austria", "ucoin-311"),
        "manat_conversion": (country_slug, period_slug) == ("azerbaijan", "ucoin-210"),
        "tabs": [
            {
                "code": code,
                "label": label,
                "count": sum(counts.values()) if code == "all" else counts.get("" if code == "uncategorized" else code, 0),
                "active": code == active,
            }
            for code, label in categories
        ],
        "active": active,
        "query": query,
        "issue_years": issue_years,
        "year_from": year_from,
        "year_to": year_to,
        "metals": metals,
        "selected_metal": metal,
        "filtered": has_search_filters or denomination_id in denominations_by_id,
        "sort": sort,
        "denomination_options": contextual_filter_options([
            (item.pk, item.name, currency.name)
            for currency in currencies for item in currency.denominations.all()
        ]),
        "selected_denomination": denominations_by_id.get(denomination_id),
        "cards": cards,
        "page": page,
        "page_filters": page_filters.urlencode(),
        "tab_filters": tab_filters.urlencode(),
        "reset_search_filters": reset_search_filters.urlencode(),
        "page_numbers": page.paginator.get_elided_page_range(page.number, on_each_side=1, on_ends=1),

    })

    patch_vary_headers(response, ("X-Catalog-Mode",))
    return response


def type_detail(request, pk):
    if request.method == "POST":
        return type_collection_action(request, pk)

    coin_type = get_object_or_404(
        CoinType.objects.select_related("denomination__currency_system__period__country__continent"),
        pk=pk,
    )
    period = coin_type.denomination.currency_system.period
    issue_queryset = coin_type.issues.order_by(F("year").desc(nulls_last=True), "mint", "variety", "pk")
    if request.user.is_authenticated:
        issue_queryset = with_specimen_controls(issue_queryset, request.user)
    issues = list(issue_queryset)
    if request.user.is_authenticated:
        attach_type_collection(issues, request.user)
    photos = list(coin_photos(coin_type, period))
    side_photos = {}
    for photo in photos:
        side_photos.setdefault(photo["side"], photo)
    response = render(request, "coins/type.html", {
        "coin_type": coin_type,
        "period": period,
        "photos": photos,
        "face_photos": [photo for photo in photos if photo["side"] != "edge"],
        "edge_photos": [photo for photo in photos if photo["side"] == "edge"],
        "side_photos": side_photos,
        "issues": issues,
        "has_varieties": any(issue.variety for issue in issues),
        "has_legacy_mintage": any(issue.mintage is not None for issue in issues),
        "other_types": coin_type.denomination.coin_types.exclude(pk=coin_type.pk),
    })

    patch_cache_control(response, private=True, no_store=True)
    return response


COIN_FILTER_HIERARCHY = (
    ("country", "Страна", "denomination__currency_system__period__country__slug",
     "denomination__currency_system__period__country__name"),
    ("period", "Период", "denomination__currency_system__period_id",
     "denomination__currency_system__period__name"),
    ("currency", "Денежная система", "denomination__currency_system_id",
     "denomination__currency_system__name"),
    ("denomination", "Номинал", "denomination_id", "denomination__name"),
)



def contextual_filter_options(rows):
    counts = Counter(title for _, title, *_ in rows)
    options = [
        (value, " · ".join((title, *filter(None, context))) if counts[title] > 1 else title)
        for value, title, *context in rows
    ]
    label_counts = Counter(title for _, title in options)
    return [
        (value, f"{title} (№ {value})" if label_counts[title] > 1 else title)
        for value, title in options
    ]


def catalog_filters(params):
    coins = CoinType.objects.all()
    filters = []
    active = {}

    def add_filter(name, label, options):
        selected = params.get(name, "")
        choices = [(str(value), value, title) for value, title in options]
        valid = {key: (value, title) for key, value, title in choices}
        if selected in valid:
            value, title = valid[selected]
            active[name] = (selected, title)
        else:
            selected, value = "", None
        filters.append({
            "name": name, "label": label, "selected": selected,
            "options": [(key, title) for key, _, title in choices],
        })
        return value

    mapping = shared.links()
    windows = {}
    aliases = {}
    for name, label, field, title_field in COIN_FILTER_HIERARCHY:
        if name == "country":
            options = shared.country_options(mapping)
        elif name == "period":
            period_ids = coins.order_by().values(field).distinct()
            periods = Period.objects.filter(pk__in=period_ids).only("name", "catalog_years")
            for period in periods:
                link = aliases.get(period.pk)
                if link:
                    period.catalog_years = link.entry['years']
            options = (
                (period.pk, f"{period.name} · {period.catalog_years}" if period.catalog_years else period.name)
                for period in sorted(periods, key=period_order)
            )
        elif name in {"currency", "denomination"}:
            period_path = "denomination__currency_system__period"
            context_fields = [
                period_path + "__country__name",
                period_path + "__name",
                period_path + "__catalog_years",
            ]
            if name == "denomination":
                context_fields.insert(0, "denomination__currency_system__name")
            rows = list(coins.order_by(title_field, *context_fields, field).values_list(
                field, title_field, *context_fields,
            ).distinct())
            if name == "denomination":
                rows.sort(key=lambda row: denomination_name_order(row[1]))
            options = contextual_filter_options(rows)
        else:
            options = coins.order_by(title_field, field).values_list(field, title_field).distinct()
        value = add_filter(name, label, options)
        if value is not None:
            if name == "country":
                scope,windows = shared.country_scope(value,mapping)
                aliases = {link.source:link for link in mapping.get(value,{}).values()}
                coins = coins.filter(scope)
            else:
                coins = coins.filter(**{field: value})

    years = CoinIssue.objects.filter(coin_type__in=coins, year__isnull=False)
    for source_id,window in windows.items():
        years = years.exclude(Q(coin_type__denomination__currency_system__period_id=source_id)
                              & ~Q(year__range=window))
    year_options = years.order_by("-year").values_list("year", flat=True).distinct()
    year = add_filter("year", "Год выпуска", ((year, str(year)) for year in year_options))
    if year is not None:
        coins = coins.filter(pk__in=years.filter(year=year).order_by().values("coin_type_id"))

    available_categories = set(coins.order_by().values_list("category", flat=True).distinct())
    categories = [(code, label) for code, label in CoinType.Category.choices if code in available_categories]
    if "" in available_categories:
        categories.append(("uncategorized", "Без категории"))
    category = add_filter("type", "Вид чекана", categories)
    if category is not None:
        coins = coins.filter(category="" if category == "uncategorized" else category)

    metals = coins.exclude(metal="").order_by("metal").values_list("metal", flat=True).distinct()
    metal = add_filter("metal", "Материал", ((metal, metal) for metal in metals))
    if metal is not None:
        coins = coins.filter(metal=metal)

    return coins, filters, active


def search(request):
    mode = request.headers.get("X-Catalog-Mode")
    query = request.GET.get("q", "").strip()[:100]
    if mode == "suggest" and not (query and (query[0].isdecimal() or len(query) >= 2)):
        response = render(request, "coins/_search_suggestions.html")
        patch_vary_headers(response, ("X-Catalog-Mode",))
        return response

    coins, filters, active = catalog_filters(request.GET)
    if mode == "filters":
        response = JsonResponse({"filters": filters})
        patch_vary_headers(response, ("X-Catalog-Mode",))
        return response


    if query:
        matching = [
            pk for pk, title, number in coins.values_list("pk", "title", "catalog_number")
            if matches_coin_query(title, number, query)
        ]
        coins = coins.filter(pk__in=matching)
        active["q"] = (query, query)

    order = ("denomination__currency_system__period__country__name", "title", "pk")
    coins = coins.select_related("denomination__currency_system__period__country").order_by(*order)
    sort = request.GET.get("sort", "")
    if sort not in {"asc", "desc", "year-asc", "year-desc"}:
        sort = ""

    if mode == "suggest":
        selected_coins = coins[:8]
    else:
        if sort in {"year-asc", "year-desc"}:
            coins = order_coins_by_year(coins, sort == "year-desc")
        elif sort:
            coins = sorted(coins, key=lambda coin: search_denomination_order(coin, sort == "desc"))
        page = Paginator(coins, 24).get_page(request.GET.get("page"))
        selected_coins = page
    cards = []
    for coin in selected_coins:
        period = coin.denomination.currency_system.period
        photos = [
            photo for photo in coin_photos(coin, period)
            if photo["side"] in {"obverse", "reverse", COMBINED_PHOTO_SIDE}
        ][:2]
        cards.append({"coin": coin, "photos": photos, "period": period})

    if mode == "suggest":
        response = render(request, "coins/_search_suggestions.html", {"cards": cards})
        patch_vary_headers(response, ("X-Catalog-Mode",))
        return response

    params = request.GET.copy()
    params.clear()
    for name, (value, _) in active.items():
        params[name] = value
    if sort:
        params["sort"] = sort
    chips = []
    for name, (_, title) in active.items():
        remaining = params.copy()
        remaining.pop(name)
        if name in {"country", "period", "currency"}:
            fields = [key for key, *_ in COIN_FILTER_HIERARCHY]
            for field in fields[fields.index(name) + 1:]:
                remaining.pop(field, None)
        chips.append({"title": title, "query": remaining.urlencode()})

    template = (
        "coins/_search_workspace.html" if mode == "replace"
        else "coins/search.html"
    )
    response = render(request, template, {
        "query": query, "filters": filters, "chips": chips, "page": page,
        "cards": cards, "page_filters": params.urlencode(), "sort": sort,
    })
    patch_vary_headers(response, ("X-Catalog-Mode",))
    return response

"""Look up change within a guest's public catalogue scope."""
from collections import defaultdict

from .coin_denominations import denomination_name_order
from .coin_guides import annotate, settings_for
from .coin_flags import COUNTRY_FLAGS
from .coin_periods import period_order
from .helper_orders import goals, holds, priorities
from .helper_years import gallery
from .models import CoinIssue, CoinType


def cover(coin, period):
    photos = gallery(coin, period)
    return next((p for p in photos if p["side"] == "reverse"), photos[0] if photos else None)


def build(request, helper, wanted, writer):
    kinds = [k for k, allowed in (("1", helper.regular), ("2", helper.commemorative)) if allowed]
    denoms = list(helper.denominations.filter(coin_types__category__in=kinds,
                  coin_types__issues__isnull=False).distinct().select_related("currency_system__period__country"))
    countries = {d.currency_system.period.country for d in denoms}
    countries = sorted(countries, key=lambda c: c.name.casefold())
    for c in countries:
        c.flag_code = COUNTRY_FLAGS.get(c.slug)
    country = next((c for c in countries if str(c.pk) == request.GET.get("country")), None)
    if len(countries) == 1:
        country = countries[0]
    ctx = dict(check_mode=True, countries=countries, country=country, writer=writer)
    if not country:
        return ctx
    denoms = [d for d in denoms if d.currency_system.period.country_id == country.pk]
    active = next((d for d in denoms if str(d.pk) == request.GET.get("denom")), None)
    ctx["active"] = active
    if not active:
        by_id = {d.pk: d for d in denoms}
        coins = CoinType.objects.filter(denomination__in=denoms, category__in=kinds,
                    issues__isnull=False).distinct().order_by("category", "-pk").select_related(
                    "denomination__currency_system")
        for coin in coins.iterator(chunk_size=200):
            d = by_id[coin.denomination_id]
            if not getattr(d, "cover", None):
                d.cover = cover(coin, d.currency_system.period)
        periods = defaultdict(list)
        for d in sorted(denoms, key=lambda d: (period_order(d.currency_system.period),
                                               denomination_name_order(d.name), d.pk)):
            periods[d.currency_system.period].append(d)
        ctx["periods"] = list(periods.items())
        return ctx

    catalogue = CoinIssue.objects.filter(coin_type__denomination=active, coin_type__category__in=kinds)
    ids = set(wanted.filter(coin_type__denomination=active).values_list("pk", flat=True))
    ranks = priorities(helper.owner_id, ids)
    found, limits = holds(helper.owner_id, ids), goals(helper.owner_id, ids)
    status = {}
    years = {}
    for pk, year in catalogue.order_by().values_list("pk", "year"):
        goal = limits.get(pk, 1)
        total = sum(h.quantity for h in found[pk])
        own = next((h.quantity for h in found[pk] if writer and h.helper_id == helper.pk), 0)
        state = 0 if pk not in ids else 1 if goal and total >= goal else 2
        status[pk] = dict(rank=ranks.get(pk), state=state, own=own, remaining=max(0, goal-total), goal=goal)
        years[year] = max(state, years.get(year, 0))

    def key(year):
        return "unknown" if year is None else str(year)

    ctx["years"] = [(key(y), y, years[y]) for y in sorted(
        years, key=lambda y: (y is None, -(y or 0)))]
    for year in years:
        if key(year) == request.GET.get("year"):
            break
    else:
        return ctx

    groups = {}
    custom = settings_for(helper.owner_id, catalogue.filter(year=year).values("coin_type_id"))
    for issue in catalogue.filter(year=year).select_related("coin_type__denomination__currency_system").order_by(
            "coin_type__category", "coin_type_id", "title", "variety", "catalog_number", "mint", "pk"):
        coin = issue.coin_type
        number = issue.catalog_number or coin.catalog_number
        code = (coin.pk, issue.title, issue.variety, number)
        if code not in groups:
            groups[code] = dict(title=issue.title or coin.title, variety=issue.variety, number=number,
                                category=coin.get_category_display(), photos=annotate(coin, gallery(coin, active.currency_system.period), custom),
                                slots=[])
        groups[code]["slots"].append(dict(pk=issue.pk, mint=issue.mint.strip(), **status[issue.pk]))
    ctx.update(checked=True, year=year, groups=list(groups.values()))
    return ctx

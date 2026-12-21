"""Build the guest year list exclusively from the grant's missing issues."""
from collections import defaultdict
from urllib.parse import urlencode

from django.db.models import Count, Q

from .coin_denominations import denomination_name_order
from .coin_periods import period_order

DENOM = "coin_type__denomination_id"


def counts(issues):
    return issues.order_by().values(DENOM).annotate(
        total=Count("pk"), saved=Count("pk", filter=Q(marked=True)))


def links(params, **changes):
    return "?" + urlencode({k: v for k, v in {**params, **changes}.items() if v})


def build(request, helper, issues, writer):
    saved = writer and request.GET.get("list") == "saved"
    query = request.GET.get("q", "").strip()[:100]
    if query:
        issues = issues.filter(Q(title__icontains=query) | Q(denomination__icontains=query) |
                               Q(mint__icontains=query) | Q(year__icontains=query) |
                               Q(variety__icontains=query) | Q(catalog_number__icontains=query) |
                               Q(coin_type__denomination__currency_system__period__country__name__icontains=query))
    params = dict(q=query, list="saved" if saved else "")
    totals = {r[DENOM]: r for r in counts(issues)}
    marked = sum(r["saved"] for r in totals.values())
    context = dict(writer=writer, marked=saved, q=query, saved_count=marked,
                   need_count=sum(r["total"] for r in totals.values()) - marked)
    groups = defaultdict(list)
    for d in helper.denominations.select_related("currency_system__period__country"):
        row = totals.get(d.pk)
        if row:
            d.amount = row["saved"] if saved else row["total"] - row["saved"]
            if d.amount:
                groups[d.currency_system.period].append(d)
    periods = sorted(groups, key=lambda p: (p.country.name.casefold(), period_order(p)))
    current = next((p for p in periods if str(p.pk) == request.GET.get("period")), None)
    if not current and periods:
        current = periods[0]
    denoms = sorted(groups.get(current, []), key=lambda d: (denomination_name_order(d.name), d.pk))
    active = next((d for d in denoms if str(d.pk) == request.GET.get("denom")), None)
    if not active and denoms:
        active = denoms[0]
    if current:
        params.update(period=current.pk, denom=active.pk)
    for d in denoms:
        d.url = links(params, denom=d.pk)
    context.update(periods=periods, current=current, denoms=denoms, active=active,
                   need_url=links(params, list=""), saved_url=links(params, list="saved"))
    if not active:
        return context

    rows = issues.filter(marked=saved, coin_type__denomination=active).order_by(
        "-year", "coin_type__category", "coin_type_id", "variety", "mint", "pk").values(
        "pk", "year", "title", "mint", "variety", "catalog_number", "coin_type_id",
        "coin_type__title", "coin_type__catalog_number")
    years = defaultdict(dict)
    mints = set()
    for row in rows:
        number = row["catalog_number"] or row["coin_type__catalog_number"]
        title = row["title"] or row["coin_type__title"]
        code = (row["coin_type_id"], title, row["variety"], number)
        group = years[row["year"]].setdefault(code, dict(
            title=title, variety=row["variety"], number=number, coins=[]))
        mint = row["mint"].strip()
        mints.add(mint)
        short, _, city = mint.partition(" — ")
        group["coins"].append(dict(id=row["pk"], mint=mint, short=short, city=city))
    context.update(years=[(year, list(groups.values())) for year, groups in years.items()],
                   mints=sorted(mints), systems=len({d.currency_system_id for d in denoms}) > 1)
    return context

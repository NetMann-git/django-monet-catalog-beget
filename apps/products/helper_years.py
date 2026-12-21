"""Build the guest year list exclusively from the grant's requested issues."""
from collections import defaultdict
from urllib.parse import urlencode

from django.db.models import Q

from .helper_orders import goals, holds, priorities
from .coin_guides import annotate, settings_for
from .coin_photos import COMBINED_PHOTO_SIDE, coin_photos
from .models import CoinType, CoinIssueWish

from .coin_denominations import denomination_name_order
from .coin_periods import period_order

DENOM = "coin_type__denomination_id"


def gallery(coin, period):
    sides = {}
    for photo in coin_photos(coin, period):
        sides.setdefault(photo["side"], photo)
    keys = [side for side in ("obverse", "reverse") if side in sides]
    if len(keys) < 2 and COMBINED_PHOTO_SIDE in sides:
        keys.append(COMBINED_PHOTO_SIDE)
    if "edge" in sides:
        keys.append("edge")
    return [sides[key] for key in keys]


def links(params, **changes):
    return "?" + urlencode({k: v for k, v in {**params, **changes}.items() if v})


def build(request, helper, issues, writer):
    saved = writer and request.GET.get("list") == "saved"
    covered = request.GET.get("list") == "covered"
    kind = request.GET.get("kind", "")
    if kind in ("1", "2"):
        issues = issues.filter(coin_type__category=kind)
    else:
        kind = ""
    query = request.GET.get("q", "").strip()[:100]
    if query:
        issues = issues.filter(Q(title__icontains=query) | Q(denomination__icontains=query) |
                               Q(mint__icontains=query) | Q(year__icontains=query) |
                               Q(variety__icontains=query) | Q(catalog_number__icontains=query) |
                               Q(coin_type__denomination__currency_system__period__country__name__icontains=query))
    rank = request.GET.get("priority", "")
    if rank not in {str(n) for n in CoinIssueWish.Priority.values}:
        rank = ""
    params = dict(priority=rank, q=query, kind=kind, list="saved" if saved else "covered" if covered else "")
    items = dict(issues.order_by().values_list("pk", DENOM))
    ranks = priorities(helper.owner_id, items)
    if rank:
        items = {pk: d for pk, d in items.items() if ranks.get(pk) == int(rank)}
    best = defaultdict(int)
    found, limits = holds(helper.owner_id, items), goals(helper.owner_id, items)
    details = {}
    totals = defaultdict(int)
    marked = need = done = 0
    for pk, denom in items.items():
        total = sum(h.quantity for h in found[pk])
        own = next((h.quantity for h in found[pk] if h.helper_id == helper.pk and writer), 0)
        goal = limits.get(pk, 1)
        full = bool(goal and total >= goal)
        marked += own
        need += int(not full)
        done += int(full and not own)
        if (saved and own) or (covered and full and not own) or (not saved and not covered and not full):
            totals[denom] += 1
            best[denom] = max(best[denom], ranks.get(pk, 0))
            details[pk] = dict(rank=ranks.get(pk), own=own, total=total, goal=goal, full=full,
                               remaining=max(0, goal-total), others=total-own)
    context = dict(priority=rank, priorities=CoinIssueWish.Priority.choices, covered=covered, covered_count=done, writer=writer, marked=saved, q=query, saved_count=marked, kind=kind,
                   regular=helper.regular, commemorative=helper.commemorative, need_count=need)
    groups = defaultdict(list)
    for d in helper.denominations.select_related("currency_system__period__country"):
        d.amount = totals[d.pk]
        if d.amount:
            groups[d.currency_system.period].append(d)
    periods = sorted(groups, key=lambda p: (-max(best[d.pk] for d in groups[p]), p.country.name.casefold(), period_order(p)))
    current = next((p for p in periods if str(p.pk) == request.GET.get("period")), None)
    if not current and periods:
        current = periods[0]
    denoms = sorted(groups.get(current, []), key=lambda d: (-best[d.pk], denomination_name_order(d.name), d.pk))
    active = next((d for d in denoms if str(d.pk) == request.GET.get("denom")), None)
    if not active and denoms:
        active = denoms[0]
    if current:
        params.update(period=current.pk, denom=active.pk)
    for d in denoms:
        d.url = links(params, denom=d.pk)
    context.update(periods=periods, current=current, denoms=denoms, active=active,
                   covered_url=links(params, list="covered"), need_url=links(params, list=""), saved_url=links(params, list="saved"))
    if not active:
        return context

    rows = issues.filter(pk__in=list(details), coin_type__denomination=active).order_by(
        "-year", "coin_type__category", "coin_type_id", "variety", "mint", "pk").values(
        "pk", "year", "title", "mint", "variety", "catalog_number", "coin_type_id",
        "coin_type__title", "coin_type__catalog_number")
    years = defaultdict(dict)
    mints = set()
    types = CoinType.objects.filter(pk__in={r["coin_type_id"] for r in rows}).select_related(
        "denomination__currency_system").in_bulk()
    custom = settings_for(helper.owner_id, types)
    photos = {pk: annotate(coin, gallery(coin, current), custom) for pk, coin in types.items()}
    for row in sorted(rows, key=lambda r: -ranks.get(r["pk"], 0)):
        number = row["catalog_number"] or row["coin_type__catalog_number"]
        title = row["title"] or row["coin_type__title"]
        code = (row["coin_type_id"], title, row["variety"], number)
        group = years[row["year"]].setdefault(code, dict(
            title=title, variety=row["variety"], number=number, coins=[], photos=photos[row["coin_type_id"]],
            category=types[row["coin_type_id"]].get_category_display()))
        mint = row["mint"].strip()
        mints.add(mint)
        short, _, city = mint.partition(" — ")
        group["coins"].append(dict(id=row["pk"], mint=mint, short=short, city=city, **details[row["pk"]]))
    context.update(years=[(year, list(groups.values())) for year, groups in years.items()],
                   mints=sorted(mints), systems=len({d.currency_system_id for d in denoms}) > 1)
    return context

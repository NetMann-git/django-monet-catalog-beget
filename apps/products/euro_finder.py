"""Euro lookup with optional authenticated guest context."""
import re

from django.db.models import Prefetch, Q
from django.shortcuts import render
from django.views.decorators.http import require_safe

from .euro_marks import MOTIFS, motifs, matches, normalize
from .coin_flags import COUNTRY_FLAGS
from .coin_photos import coin_photos, COMBINED_PHOTO_SIDE
from .models import CoinType, CoinIssue

VALUES = {1: "1 цент", 2: "2 цента", 5: "5 центов", 10: "10 центов",
          20: "20 центов", 50: "50 центов", 100: "1 евро", 200: "2 евро"}


def cents(denom):
    for text in (denom.name, denom.slug):
        match = re.fullmatch(r"(1|2|5|10|20|50)[\s-]*(евро|euro|(?:евро)?цент(?:а|ов)?|(?:euro)?cents?)",
                             text.strip().casefold())
        if match:
            return int(match[1]) * (100 if match[2] in ("евро", "euro") else 1)
    return None


def dates(coin):
    years = {i.year for i in coin.releases if i.year}
    if not years:
        span = re.fullmatch(r"\s*(\d{4})(?:\s*[-–—]\s*(\d{4}))?\s*", coin.issue_range)
        if span:
            start, end = int(span[1]), int(span[2] or span[1])
            if 0 <= end - start <= 100:
                years.update(range(start, end + 1))
    return years


def ranges(years):
    spans = []
    for year in sorted(years):
        if spans and year == spans[-1][1] + 1:
            spans[-1][1] = year
        else:
            spans.append([year, year])
    return ", ".join(str(a) if a == b else f"{a}–{b}" for a, b in spans)


@require_safe
def finder(request):
    return render_finder(request)


def add_choices(cards, helper, wanted, year, commemorative):
    from .helper_orders import goals, holds

    enabled = helper.commemorative if commemorative else helper.regular
    allowed = set(helper.denominations.values_list("pk", flat=True)) if enabled else set()
    mapping = {}
    for card in cards:
        card["choices"] = []
        for coin in card["types"]:
            if coin.denomination_id in allowed:
                mapping[coin.pk] = card
                card["assigned"] = True
    releases = CoinIssue.objects.filter(coin_type_id__in=mapping).order_by("-year", "mint", "pk")
    if year:
        releases = releases.filter(year=year)
    ids = set(wanted.filter(pk__in=releases.values("pk")).values_list("pk", flat=True))
    limits, entries = goals(helper.owner_id, ids), holds(helper.owner_id, ids)
    for issue in releases:
        card = mapping[issue.coin_type_id]
        rows = entries[issue.pk]
        card["choices"].append(dict(
            id=issue.pk, year=str(issue.year or "Год не указан"),
            mint=issue.mint.strip() or "Двор не указан",
            detail=" · ".join(filter(None, [issue.title, issue.variety, issue.catalog_number])),
            wanted=issue.pk in ids, goal=limits.get(issue.pk, 1),
            total=sum(h.quantity for h in rows),
            own=next((h.quantity for h in rows if h.helper_id == helper.pk), 0)))


def render_finder(request, helper=None, wanted=None, writer=False):
    value = next((v for v in VALUES if str(v) == request.GET.get("value")), None)
    commemorative = request.GET.get("kind") == "jubilee"
    if commemorative:
        value = 200
    base = "denomination__currency_system"
    catalog = CoinType.objects.filter(
        Q(denomination__currency_system__slug="euro") |
        Q(denomination__currency_system__period__name="Европейский союз (Евро)"),
    ).exclude(denomination__currency_system__period__country__slug="eu").select_related(
        base + "__period__country").order_by("pk")
    regular = catalog.filter(category=CoinType.Category.REGULAR)
    types = catalog.filter(category=CoinType.Category.COMMEMORATIVE) if commemorative else regular
    if value:
        types = types.prefetch_related(Prefetch("issues", queryset=CoinIssue.objects.only(
            "coin_type_id", "year").order_by(), to_attr="releases"))
    faces, variants, years, countries = {}, [], set(), {}
    for coin in regular:
        unit = cents(coin.denomination)
        if unit not in VALUES:
            continue
        period = coin.denomination.currency_system.period
        score = (period.country.slug == "germany", coin.issue_range[-4:], coin.pk)
        if unit in faces and faces[unit][0] >= score:
            continue
        reverse = next((p for p in coin_photos(coin, period) if p["side"] == "reverse"), None)
        if reverse:
            faces[unit] = score, reverse
    for coin in types if value else ():
        unit = cents(coin.denomination)
        if unit != value:
            continue
        period = coin.denomination.currency_system.period
        country = period.country
        sides = {p["side"]: p for p in coin_photos(coin, period)}
        years_here = dates(coin)
        years.update(years_here)
        countries[country.slug] = country.name
        face = sides.get("obverse") or sides.get(COMBINED_PHOTO_SIDE)
        variants.append((country, coin, years_here, face))
    raw_year = request.GET.get("year", "")
    year = int(raw_year) if re.fullmatch(r"[12][0-9]{3}", raw_year) else None
    if year:
        years.add(year)
    selected = request.GET.get("country", "")
    if selected not in countries:
        selected = ""
    motif = request.GET.get("motif", "")
    if commemorative or motif not in {m[0] for m in MOTIFS}:
        motif = ""
    legend = request.GET.get("legend", "")[:64]
    needle = normalize(legend)
    grouped = {}
    for country, coin, span, face in variants:
        if (selected and selected != country.slug) or (year and year not in span):
            continue
        if motif and motif not in motifs(country.slug, value, coin):
            continue
        if commemorative:
            if needle and not any(needle in normalize(field) for field in
                                  (coin.title, coin.obverse_legend, coin.obverse_description, coin.catalog_number)):
                continue
        elif not matches(country.slug, coin, needle, year, span):
            continue
        key = country.pk, face["url"] if face and not commemorative else coin.pk
        card = grouped.setdefault(key, dict(country=country, flag=COUNTRY_FLAGS.get(country.slug),
                                            face=face, types=[], years=set()))
        card["types"].append(coin)
        card["years"].update(span)
    for card in grouped.values():
        card["period"] = ranges(card["years"]) or card["types"][0].issue_range or "Годы не указаны"
        card["description"] = card["types"][0].obverse_description
    cards = sorted(grouped.values(), key=lambda c: (c["country"].name.casefold(),
                   -max(c["years"], default=0), c["types"][0].pk))
    if commemorative:
        cards.sort(key=lambda c: -max(c["years"], default=0))
    if helper and cards:
        add_choices(cards, helper, wanted, year, commemorative)
    return render(request, "coins/euro_finder.html", dict(
        commemorative=commemorative, motif=motif, motifs=MOTIFS, legend=legend,
        guest_mode=bool(helper), writer=writer,
        units=[(n, label, faces.get(n, (None, None))[1]) for n, label in VALUES.items()],
        value=value, label=VALUES.get(value), years=sorted(years, reverse=True), year=year,
        countries=sorted(countries.items(), key=lambda pair: pair[1]), selected=selected, cards=cards,
        total=len({c["country"].pk for c in cards}), combined=COMBINED_PHOTO_SIDE))

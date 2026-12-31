"""Read-only links between country entries for a single historical period."""
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from django.db.models import Q

from .models import CoinIssue, CoinType, Country, Period

FIELD = 'denomination__currency_system__period_id'


@lru_cache(maxsize=1)
def geography():
    groups = defaultdict(dict)
    historical = set()
    path = Path(__file__).with_name('fixtures') / 'ucoin_geography.json'
    for country in json.loads(path.read_text(encoding='utf-8'))['countries']:
        slug = country['slug']
        if country['group'] == 'historical-countries':
            historical.add(slug)
        for period in country['periods']:
            groups['ucoin-' + str(period['id'])][slug] = period
    return {key: members for key, members in groups.items()
            if len(members)>1 and historical.intersection(members)}, historical


def bounds(years):
    values = [int(x) for x in re.findall(r'\b\d{4}\b', years)]
    return (min(values),max(values)) if len(values)==2 else None


@dataclass(frozen=True)
class Link:
    source: int
    entry: dict
    local: int | None
    window: tuple | None

    def display(self, country, slug):
        # Used only when a geography import skipped a placeholder.
        return Period(pk=self.source, country=country, slug=slug, name=self.entry['name'],
                      catalog_years=self.entry['years'], source_url=self.entry['url'])

    def condition(self):
        condition = Q(**{FIELD:self.source})
        if self.window:
            condition &= Q(pk__in=visible_ids(self.source,self.window))
        return condition


def visible_ids(source, window):
    # Undated types remain discoverable if no issue year or range is known.
    types = CoinType.objects.filter(**{FIELD:source}).order_by()
    issues = CoinIssue.objects.filter(coin_type__in=types,year__isnull=False).order_by()
    included = set(issues.filter(year__range=window).values_list('coin_type_id',flat=True))
    for pk, years in types.exclude(pk__in=issues.values('coin_type_id')).values_list('pk','issue_range'):
        years = [int(x) for x in re.findall(r'\b\d{4}\b',years)]
        if not years or (max(years)>=window[0] and min(years)<=window[1]):
            included.add(pk)
    return included


def links(only=None):
    """Prefer own data, then historical issuer, then one unambiguous populated sibling."""
    groups,historical = geography()
    if only is not None:
        if only not in groups:
            return {}
        groups = {only:groups[only]}
    rows = Period.objects.filter(slug__in=groups).values_list(
        'slug','country__slug','pk','catalog_years').order_by()
    by_slug = defaultdict(dict)
    for slug,country,pk,years in rows:
        if country in groups[slug]:
            by_slug[slug][country] = (pk,years)
    populated = set(CoinType.objects.filter(denomination__currency_system__period__slug__in=groups)
                    .order_by().values_list(FIELD,flat=True).distinct())
    result = defaultdict(dict)
    for slug,entries in by_slug.items():
        available = {c for c,(pk,_) in entries.items() if pk in populated}
        preferred = available & historical or available
        if len(preferred)!=1:
            continue
        owner = next(iter(preferred))
        source,years = entries[owner]
        original = bounds(years or groups[slug][owner]['years'])
        for country,entry in groups[slug].items():
            if country in available:
                continue
            local,dates = entries.get(country,(None,''))
            window = bounds(dates or entry['years'])
            if original and window and window[0]<=original[0] and window[1]>=original[1]:
                window = None
            result[country][slug] = Link(source,entry,local,window)
    return result


def shared_count(link, counts, coins, cache):
    if not link.window or not counts.get(link.source):
        return counts.get(link.source,0)
    key = link.source,link.window
    if key not in cache:
        cache[key] = coins.filter(link.condition()).count()
    return cache[key]


def country_options(mapping):
    countries = Country.objects.filter(
        Q(slug__in=list(mapping)) |
        Q(periods__currency_systems__denominations__coin_types__isnull=False)
    )
    return countries.order_by('name','slug').values_list('slug','name').distinct()


def country_scope(slug,mapping):
    native = Q(denomination__currency_system__period__country__slug=slug)
    sources = []
    windows = {}
    for link in mapping.get(slug,{}).values():
        if link.window:
            windows[link.source] = link.window
            native |= link.condition()
        else:
            sources.append(link.source)
    return native | Q(**{FIELD+'__in':sources}),windows

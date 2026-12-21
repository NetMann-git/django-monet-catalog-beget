"""Read-only face values for a guest's currently visible holds."""
import re
from collections import Counter
from fractions import Fraction

from django.db.models import Sum

from .coin_denominations import denomination_value
from .models import HelperHold

# Scale only the numeric token. The catalogue sorting key treats every
# "грош" as 1/100, including historical currencies with other ratios.
MAJOR = re.compile(
    r"евро|злот(?:ый|ых|ого|ые|ы|ых польских|а)|рубл(?:ь|я|ей)|марк(?:а|и|ок|у)?|марок|"
    r"франк(?:а|ов)?|лир[аы]?|крон[аы]?|шиллинг(?:а|ов)?|форинт(?:а|ов)?|"
    r"пенгё|лев(?:а|ов)?|лек(?:а|ов)?|драм(?:а|ов)?|манат(?:а|ов)?|"
    r"доллар(?:а|ов)?|фунт(?:а|ов)?(?: стерлингов)?|динар(?:а|ов)?|"
    r"эскудо|драхм[аы]?|песет[аы]?|гульден(?:а|ов)?|флорин(?:а|ов)?|"
    r"апсар(?:а|ов)?|йен[аы]?|иен[аы]?|грив(?:на|ны|ен)|тенге|динер(?:а|ов)?"
)
MINOR = re.compile(
    r"(?:евро)?цент(?:а|ов)?|копе(?:йка|йки|ек)|пфенниг(?:а|ов)?|грош(?:а|ей)?|"
    r"гроши|грошен(?:а|ов)?|филлер(?:а|ов)?|стотин(?:ка|ки|ок)|"
    r"сантим(?:а|ов)?|чентезимо|чентезими|сентаво|эре|эйрир|эйрар|аурар|"
    r"лепт[аы]?|сентим[оы]?|сентимос|геллер(?:а|ов)?|люм[аы]?|гяпик(?:а|ов)?|"
    r"фенинг(?:а|ов)?|раппен(?:а|ов)?|циндар(?:а|ов)?|циндарк[аи]|пенс(?:а|ов)?|пенни"
)


def face(name, slug):
    text = " ".join(name.lower().split())
    text = re.sub(r"(?<=\d) (?=\d{3}(?: |$))", "", text)
    number, _, unit = text.partition(" ")
    value = denomination_value(number)
    if not value or not unit:
        return None
    if slug == "pre-decimal-pound-sterling":
        for pattern, divisor in [(r"шиллинг(?:а|ов)?", 20), (r"пенс(?:а|ов)?|пенни", 240),
                                 (r"фартинг(?:а|ов)?", 960), (r"крон[аы]?", 4)]:
            if re.fullmatch(pattern, unit):
                return value / divisor
    if MAJOR.fullmatch(unit):
        return value
    if MINOR.fullmatch(unit):
        return value / 100
    return None


def display(value):
    # Keep recurring historic fractions exact.
    for places in range(2, 9):
        scaled = value * 10**places
        if scaled.denominator == 1:
            whole, part = divmod(int(scaled), 10**places)
            return f"{whole},{part:0{places}d}"
    return str(value)


def summary(helper, issues, field="quantity"):
    prefix = "issue__coin_type__denomination__"
    system = prefix + "currency_system__"
    rows = (HelperHold.objects.filter(helper=helper, issue__in=issues)
            .filter(**{field + "__gt": 0}).order_by().values_list(system+"pk", system+"slug", system+"name",
                                    system+"period__country__name", system+"period__name",
                                    prefix+"name").annotate(total=Sum(field)))
    groups = {}
    count = 0
    for pk, slug, name, country, period, denom, qty in rows:
        euro = (slug == "euro" or name.casefold() == "евро" or
                bool(re.search(r" евро(?:цент(?:а|ов)?)?$", denom.casefold())))
        key = "EUR" if euro else pk
        group = groups.setdefault(key, dict(title="Евро · EUR" if euro else name,
                                            scope="" if euro else f"{country} · {period}",
                                            count=0, lines=Counter(), missing=0))
        group["lines"][face(denom, slug), denom] += qty
        group["count"] += qty
        count += qty
    for group in groups.values():
        amount = Fraction()
        lines = []
        for (price, label), qty in sorted(group["lines"].items(),
                                          key=lambda x: (x[0][0] is None, x[0][0], x[0][1])):
            if price is None:
                group["missing"] += qty
            else:
                amount += price * qty
            lines.append((label, qty, display(price * qty) if price else None))
        group.update(lines=lines, amount=display(amount) if amount else None)
    return dict(count=count, currencies=sorted(groups.values(), key=lambda g: (g["title"], g["scope"])))

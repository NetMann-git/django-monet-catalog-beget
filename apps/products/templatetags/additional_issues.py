"""Presentation links only. Issue IDs, import keys and collection actions stay independent."""
import json
from pathlib import Path
from collections import defaultdict
from django import template

register = template.Library()
RULES = json.loads((Path(__file__).resolve().parents[1] / 'additional_issues.json').read_text(encoding='utf8'))
INDEX = defaultdict(list)
for rule in RULES:
    INDEX[tuple(rule['key'])].append(rule)


def type_key(coin):
    d = coin.denomination
    s = d.currency_system
    p = s.period
    return p.country.slug, p.slug, s.slug, d.slug, coin.catalog_number


def match(issues, rule):
    rows = [i for i in issues if (i.year, i.mint) == (rule['year'], rule['mint'])]
    parents = [i for i in rows if i.variety == rule['parent']]
    children = [i for i in rows if i.variety == rule['child']]
    if len(parents) == len(children) == 1 and parents[0].pk != children[0].pk:
        return parents[0], children[0]


@register.simple_tag
def additional_groups(coin, issues):
    rules = INDEX.get(type_key(coin), ())
    links = []
    for rule in rules:
        pair = match(issues, rule)
        if pair:
            links.append((*pair, rule))
    children = [c.pk for p,c,r in links]
    if len(set(children)) != len(children) or any(p.pk in children for p,c,r in links):
        links, children = [], []
    rows = [(i, [(c,r) for p,c,r in links if p.pk == i.pk]) for i in issues if i.pk not in children]
    return dict(rows=rows, varieties=any(i.variety for i,extra in rows))


@register.filter
def set_label(issue):
    if issue.variety in CHILD_LABELS:
        for r in INDEX.get(type_key(issue.coin_type), ()):
            if (issue.year,issue.mint,issue.variety) == (r['year'],r['mint'],r['child']):
                return f"{issue.variety} · {r['name']} · {r['finish']}"
    return issue.variety


CHILD_LABELS = {r['child'] for r in RULES}

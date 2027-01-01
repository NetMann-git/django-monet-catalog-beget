import json
from pathlib import Path

PLAN = json.loads(Path(__file__).with_suffix('.json').read_text(encoding='utf-8'))
INDEX = {(tuple(g['key']),g['year'],g['mint']): g for g in PLAN}


def current_label(key, lookup):
    group = INDEX.get((key, lookup['year'], lookup['mint']))
    if group:
        for a,b in zip(group['before'], group['after']):
            if lookup['variety'] == a['variety']:
                return b['variety']
    return lookup['variety']


def guard449(coin, key, lookup):
    group = INDEX.get((key, lookup['year'], lookup['mint']))
    if not group:
        return
    old = [i['variety'] for i in group['before']]
    if lookup['variety'] in old:
        raise ValueError('Устаревший пакет. Используйте данные шага 449.')
    if coin.pk and coin.issues.filter(year=group['year'], mint=group['mint'], variety__in=old).exists():
        raise ValueError('Для сохранения связей сначала выполните merge_issues449.')

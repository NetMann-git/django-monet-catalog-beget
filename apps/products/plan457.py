import json
from pathlib import Path

PLAN = json.loads(Path(__file__).with_suffix('.json').read_text(encoding='utf-8'))
INDEX = {(tuple(g['key']),g['year'],g['mint']): g for g in PLAN}


def guard457(key, lookup):
    rule = INDEX.get((tuple(key), lookup['year'], lookup['mint']))
    if rule and lookup['variety'] == rule['before'][1]['variety']:
        raise ValueError('Неподтверждённый набор Израиля. Используйте пакет после шага 457.')

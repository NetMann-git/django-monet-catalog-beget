"""One reviewed set of issue aliases. No matching by row order."""
import json
from pathlib import Path

PLAN = json.loads(Path(__file__).with_suffix('.json').read_text(encoding='utf-8'))
ALIASES = {
    (tuple(r['key']), r['year'], r['mint'], r[side]): r
    for r in PLAN for side in ('old', 'new')
}


def guard_import(coin, key, lookup):
    row = ALIASES.get((key, lookup['year'], lookup['mint'], lookup['variety']))
    if not row:
        return
    if lookup['variety'] == row['old']:
        raise ValueError('Устаревший файл каталога. Используйте JSON после шага 447.')
    if coin.pk and coin.issues.filter(year=row['year'], mint=row['mint'], variety=row['old']).exists():
        raise ValueError('Сначала обновите существующие выпуски командой fix_varieties447.')

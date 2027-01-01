"""Read-only comparison of issues. All output is advisory."""
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

GRADES = ('unc', 'bu', 'proof')
PHYSICAL = ('issuer', 'denomination', 'catalog_number', 'metal', 'composition',
            'shape', 'edge', 'weight_g', 'diameter_mm', 'thickness_mm')
LABELS = {'candidate': 'Кандидат', 'review': 'Нужна проверка', 'keep': 'Оставить отдельно'}
EXACT = {'unc': {'unc'}, 'bu': {'bu'}, 'proof': {'proof'}, 'пруф': {'proof'},
         'для обращения': {'unc'}, 'чеканка для обращения': {'unc'}}
SETS = {'годовой набор', 'годовой набор proof', 'коллекционный набор', 'набор bu',
        'наборы bu', 'карточка bu', 'роллы', 'чеканка для наборов'}
PLACEHOLDER = re.compile(r'(позиция|строка)\s+\d+|уточн|прочая разновидность|основная запись')
MARK = re.compile(r'гурт|клейм|штемпел|звезд|звёзд|кадуцей|знак[аи]? двор|монетн.{1,4} знак|надчекан|рифлен|ободок|ориентац|разновидност', re.I)


def inspect_group(rows):
    cells, reasons, risks = {}, [], []
    for field in PHYSICAL:
        vals = {str(r.get(field) or '').strip() for r in rows}
        if len(vals - {''}) > 1:
            reasons.append('Различается характеристика ' + field)
        elif len(vals) > 1:
            risks.append('Не у всех заполнено поле ' + field)
    if not rows[0]['year']:
        risks.append('Год неизвестен')
    if not rows[0]['mint'].strip():
        risks.append('Двор не указан')
    if rows[0]['country_slug'] in ('luxembourg', 'malta') and rows[0]['currency']=='euro':
        risks.append('Проверить знаки двора у евро в разных исполнениях')
    for r in rows:
        if r.get('conflict'):
            reasons.append('Расхождение между пакетами импорта')
        name = r['variety'].strip().casefold()
        note = r.get('mintage_note') or ''
        if r.get('mintage') is not None:
            risks.append('Есть общий тираж вне трёх столбцов')
        present = set()
        r['cells'] = []
        for g in GRADES:
            amount = r.get('mintage_'+g)
            unknown = r.get('mintage_'+g+'_unknown')
            value = f'{amount:,}'.replace(',', ' ') if amount is not None else '+' if unknown else '—'
            r['cells'].append(value)
            if value == '—':
                continue
            present.add(g)
            if amount is not None and unknown:
                reasons.append('Противоречивый признак неизвестного тиража')
            if g in cells:
                reasons.append('Повтор столбца '+g.upper()+' · тиражи не складываются')
            cells[g] = value
        if not present:
            reasons.append('Нет данных UNC, BU и Proof')
        if name in EXACT:
            if EXACT[name] != present:
                risks.append('Подпись не соответствует исполнению')
        elif PLACEHOLDER.search(name):
            risks.append('Техническая подпись может скрывать разновидность')
        elif name in SETS or 'партия' in name:
            risks.append('Проверить состав набора и совпадение знаков')
        elif name:
            reasons.append('Содержательная или иная отдельная подпись')
        if MARK.search(note+' '+(r.get('title') or '')):
            risks.append('Проверить описание и примечание к тиражу')
        if note:
            risks.append('Есть примечание источника')
    if len(cells)<2:
        reasons.append('Нет разных исполнений')
    state = 'keep' if reasons else 'review' if risks else 'candidate'
    return dict(rows=rows, state=state, label=LABELS[state],
                why=' · '.join(dict.fromkeys(reasons+risks)) or 'Столбцы дополняют друг друга',
                preview=[] if reasons else [cells.get(g,'—') for g in GRADES])


def analyse(records):
    groups = defaultdict(list)
    total = orphan = 0
    for row in records:
        total += 1
        if row['type_id'] is None:
            orphan += 1
            continue
        groups[row['type_id'], row['year'], row['mint']].append(row)
    result = [inspect_group(a) for a in groups.values() if len(a)>1]
    result.sort(key=lambda g:(list(LABELS).index(g['state']),g['rows'][0]['country'],g['rows'][0]['type_title']))
    counts = Counter(g['state'] for g in result)
    return dict(total=total, orphan=orphan, single=len(groups)-len(result), groups=result,
                stats=[(LABELS[k], counts[k], sum(len(g['rows']) for g in result if g['state']==k))
                       for k in LABELS])


COUNTRIES = {
    'albania': 'Албания',
    'austria': 'Австрия',
    'azerbaijan': 'Азербайджан',
    'belgium': 'Бельгия',
    'cyprus': 'Кипр',
    'czech_republic': 'Чехия',
    'finland': 'Финляндия',
    'france': 'Франция',
    'gibraltar': 'Гибралтар',
    'hungary': 'Венгрия',
    'israel': 'Израиль',
    'italy': 'Италия',
    'kazakhstan': 'Казахстан',
    'latvia': 'Латвия',
    'lithuania': 'Литва',
    'luxembourg': 'Люксембург',
    'malta': 'Мальта',
    'monaco': 'Монако',
    'netherlands': 'Нидерланды',
    'romania': 'Румыния',
    'russia': 'Россия',
    'san_marino': 'Сан-Марино',
    'slovenia': 'Словения',
    'spain': 'Испания',
    'switzerland': 'Швейцария',
    'turkey': 'Турция',
    'united_kingdom': 'Великобритания',
    'ussr': 'СССР',
    'yugoslavia': 'Югославия',
}


def files_rows(paths):
    # Repeated manifests may add photos or fields to an existing issue.
    records = {}
    for path in paths:
        data = json.loads(Path(path).read_text(encoding='utf-8-sig'))
        if not isinstance(data, dict):
            continue
        for coin in data.get('coins', []):
            key = tuple(coin[k] for k in ('country','period','currency','denomination','catalog_number'))
            for issue in coin.get('issues', []):
                year, mint, variety = issue['year'], issue.get('mint',''), issue.get('variety','')
                row = records.setdefault((key,year,mint,variety), dict(
                    type_id=key, country=COUNTRIES.get(key[0], key[0]), country_slug=key[0], currency=key[2],
                    period=key[1], type_title=coin['fields'].get('title') or key[3], number=key[4],
                    year=year, mint=mint, variety=variety, sources=[]))
                row['sources'].append(Path(path).name)
                for k,v in issue['fields'].items():
                    if k in row and row[k]!=v and (k in PHYSICAL or k.startswith('mintage')):
                        row['conflict']=True
                    row[k]=v
    return records.values()

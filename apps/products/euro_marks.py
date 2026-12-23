"""Visual cues for regular euro national faces, keyed by catalogue country slug."""
import re
import unicodedata

MOTIFS = [
    ('portrait', '👤', 'Портрет'), ('person', '🚶', 'Фигура человека'),
    ('bird', '🦅', 'Птица'), ('animal', '🦌', 'Животное'),
    ('plant', '🌿', 'Растение'), ('building', '🏛️', 'Здание'),
    ('arms', '🛡️', 'Герб'), ('crown', '👑', 'Корона'),
    ('map', '🗺️', 'Карта'), ('ship', '⛵', 'Корабль'),
    ('mountain', '⛰️', 'Горы'), ('other', '🔎', 'Другой рисунок'),
]

# Copper, gold-coloured, one and two euro. A single cell covers all values.
DESIGNS = {
    'andorra': 'animal bird|building|building|arms',
    'austria': 'plant|building|portrait|portrait',
    'belgium': 'portrait crown',
    'bulgaria': 'person animal|person animal|portrait|portrait',
    'croatia': 'other|portrait|animal|map',
    'cyprus': 'animal|ship|other',
    'estonia': 'map',
    'finland': 'animal arms crown|animal arms crown|bird|plant',
    'france': 'portrait|person|plant|plant',
    'germany': 'plant|building|bird',
    'greece': 'ship|portrait|bird|person animal',
    'ireland': 'other',
    'italy': 'building|person|person|portrait',
    'latvia': 'arms|arms|portrait',
    'lithuania': 'arms person animal',
    'luxembourg': 'portrait',
    'malta': 'building|arms|other',
    'monaco': 'arms crown|other|portrait',
    'netherlands': 'portrait',
    'portugal': 'arms other',
    'slovakia': 'mountain arms|building arms|other',
    'spain': 'building|portrait',
}
MARKS = {
    'andorra':'ANDORRA', 'bulgaria':'БЪЛГАРИЯ', 'croatia':'HRVATSKA',
    'cyprus':'ΚΥΠΡΟΣ · KIBRIS', 'estonia':'EESTI', 'france':'RF',
    'ireland':'ÉIRE', 'italy':'RI', 'latvia':'LATVIJA', 'lithuania':'LIETUVA',
    'luxembourg':'LËTZEBUERG', 'malta':'MALTA', 'monaco':'MONACO',
    'netherlands':'NEDERLANDEN', 'portugal':'PORTUGAL · PORTVGAL',
    'san-marino':'SAN MARINO', 'slovakia':'SLOVENSKO', 'slovenia':'SLOVENIJA',
    'spain':'ESPAÑA', 'vatican':'CITTÀ DEL VATICANO',
}


def motifs(slug, unit, coin):
    text = (coin.title + ' ' + coin.obverse_description).casefold()
    if slug == 'vatican':
        return ['arms'] if ('sede vacante' in text or 'герб' in text or
                            ('франциск' in text and coin.issue_range.startswith('2017'))) else ['portrait']
    if slug == 'san-marino':
        if 'герб' in text:
            return ['arms']
        if 'святой марин' in text or 'статуя' in text or 'портрет' in text:
            return ['person', 'portrait']
        return ['building']
    if slug == 'slovenia':
        return {1:['bird'], 2:['other'], 5:['person'], 10:['building'],
                20:['animal'], 50:['mountain']}.get(unit, ['portrait'])
    if slug == 'france' and unit >= 100 and 'гюго' in text:
        return ['portrait']
    if slug == 'france' and 10 <= unit <= 50 and 'сеятель' not in text:
        return ['portrait']
    if slug == 'italy' and unit in (10, 50):
        return ['person', 'portrait' if unit == 10 else 'animal']
    if slug == 'monaco' and 'монограмм' in text:
        return ['other', 'crown']
    parts = DESIGNS.get(slug, 'other').split('|')
    group = 0 if unit < 10 else 1 if unit < 100 else 2 if unit == 100 else 3
    return parts[min(group, len(parts)-1)].split()


def normalize(value):
    plain = unicodedata.normalize('NFKD', value.casefold())
    return ''.join(ch for ch in plain if ch.isalnum())


def matches(slug, coin, needle, year, span):
    if not needle:
        return True
    marks = [MARKS.get(slug, '')]
    if slug == 'italy':
        marks.append('ITALIA')
    if slug in ('belgium', 'finland'):
        start = 2008 if slug == 'belgium' else 2007
        if (year or max(span, default=0)) >= start:
            marks.append('BE' if slug == 'belgium' else 'FI')
    if slug != 'finland':
        marks.append(coin.obverse_legend)
    return any(needle in normalize(part) for mark in marks
               for part in re.split(r'[·;|\n]', mark) if 'год чеканки' not in part.casefold())

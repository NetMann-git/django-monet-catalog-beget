"""Portable MOONeta audit. Standard library only, no Django initialization."""
import hashlib
import json
import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

ERRORS = {'schema', 'duplicate', 'type_duplicate', 'link', 'amount', 'url', 'missing_file'}
LABELS = {
    'schema':'Структура данных', 'duplicate':'Дубли выпусков', 'type_duplicate':'Повтор типа',
    'technical':'Технические названия', 'finish':'Возможное объединение качеств',
    'obverse':'Нет аверса', 'reverse':'Нет реверса', 'missing_file':'Нет файла фотографии',
    'metal':'Металл не указан', 'size':'Масса и размеры', 'amount':'Противоречивый тираж',
    'total':'Сверить общий тираж', 'gap':'Пропуски лет', 'years':'Год за границами периода',
    'url':'Некорректная ссылка', 'empty':'Нет выпусков', 'link':'Нарушена связь',
}
TECH = re.compile(r'(?:строка|позиция|вариант|разновидность)\s*№?\s*\d+|уточняется|основная запись', re.I)
FINISH = {'','unc','bu','proof','пруф','для обращения','чеканка для обращения'}
KEY = ('country','period','currency','denomination','catalog_number')
GRADES = ('mintage_unc','mintage_bu','mintage_proof')


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def valid_url(value):
    try:
        u = urlsplit(value)
        return bool(u.scheme in ('http','https') and u.hostname and not re.search(r'\s',value)
                    and (u.port is None or u.port > 0))
    except (ValueError,TypeError,AttributeError):
        return False


def audit(coins, exists=None):
    """Yield (coin, code, message). exists optionally checks paths relative to MEDIA_ROOT."""
    seen = set()
    for pos,c in enumerate(coins,1):
        if not isinstance(c,dict):
            yield {},'schema',f'Карточка {pos} не является объектом'
            continue
        key = tuple(str(c.get(k) or '').strip().casefold() for k in KEY)
        if not all(key):
            yield c,'schema',f'Карточка {pos} · неполный ключ типа'
        elif key in seen:
            yield c,'type_duplicate','Совпадают страна, период, система, номинал и номер'
        seen.add(key)
        f,photos,issues = c.get('fields'),c.get('photos',{}),c.get('issues',[])
        if not isinstance(f,dict) or not isinstance(photos,dict) or not isinstance(issues,list):
            yield c,'schema','Проверьте поля, фотографии и список выпусков'
            continue
        if not str(f.get('metal') or '').strip():
            yield c,'metal','Не заполнен металл типа'
        for field,name in [('weight_g','Масса'),('diameter_mm','Диаметр'),('thickness_mm','Толщина')]:
            if f.get(field) is not None:
                try:
                    v=Decimal(str(f[field]))
                    if not v.is_finite() or v<=0:
                        raise ValueError
                except (ValueError,InvalidOperation):
                    yield c,'size',name+' · требуется положительное число'
        if f.get('source_url') and not valid_url(f['source_url']):
            yield c,'url','Источник типа'
        paths=set()
        for side,p in photos.items():
            if not isinstance(p,dict) or not isinstance(p.get('path'),str) or not p['path'].strip():
                yield c,'schema',f'{side} · нет пути к файлу'
                continue
            paths.add(side)
            if exists and not exists(p['path']):
                yield c,'missing_file',f"{side} · {p['path']}"
            for field in ('source','terms_url'):
                if p.get(field) and not valid_url(p[field]):
                    yield c,'url',f'{side} · {field}'
        for side in ('obverse','reverse'):
            if not paths.intersection((side,'obverse_reverse')):
                yield c,side,LABELS[side]
        if not issues:
            yield c,'empty','У типа нет выпусков'
        years=set()
        unique=set()
        groups=defaultdict(list)
        bounds=re.fullmatch(r'\s*(\d{3,4})\s*[-–—]\s*(\d{3,4})\s*',str(c.get('period_years','')))
        for n,i in enumerate(issues,1):
            if (not isinstance(i,dict) or type(i.get('year')) is not int or
                    not isinstance(i.get('fields',{}),dict)):
                yield c,'schema',f'Выпуск {n} · проверьте год и поля'
                continue
            year=i['year']
            years.add(year)
            mint,variety=(str(i.get(k) or '').strip().casefold() for k in ('mint','variety'))
            ident=(year,mint,variety)
            title=' · '.join(filter(None,[str(year),mint,variety]))
            if ident in unique:
                yield c,'duplicate',title
            unique.add(ident)
            if TECH.search(variety):
                yield c,'technical',title
            if bounds and not int(bounds[1])<=year<=int(bounds[2]):
                yield c,'years',title+' · '+bounds[0]
            m=i.get('fields',{})
            grades={k for k in GRADES if m.get(k) is not None or m.get(k+'_unknown')}
            groups[year,mint].append((variety,grades))
            nums=[m[k] for k in (*GRADES,'mintage') if m.get(k) is not None]
            if any(type(x) is not int or x<=0 for x in nums) or any(
                    m.get(k) is not None and m.get(k+'_unknown') for k in grades):
                yield c,'amount',title+' · проверьте число и отметку неизвестного тиража'
            elif m.get('mintage') and sum(m.get(k) or 0 for k in GRADES)>m['mintage']:
                yield c,'total',title+' · сумма по качествам больше общего тиража'
        for (year,mint),rows in groups.items():
            grades=set().union(*(g for _,g in rows))
            if (len(rows)>1 and all(g and (v in FINISH or TECH.search(v)) for v,g in rows)
                    and len(grades)==sum(len(g) for _,g in rows)):
                yield c,'finish',f"{year} · {mint or 'без двора'} · раздельные тиражи, сверить разновидности"
        if str(f.get('category'))=='1':
            ordered=sorted(years)
            gaps=[str(a+1) if b-a==2 else f'{a+1}–{b-1}' for a,b in zip(ordered,ordered[1:]) if b-a>1]
            if gaps:
                yield c,'gap',', '.join(gaps)+' · возможен перерыв чеканки'


def check_payload(payload, exists=None):
    if not isinstance(payload,dict) or not isinstance(payload.get('coins'),list) or not payload['coins']:
        return [{'code':'schema','level':'error','message':'Нет списка монет','key':[]}]
    return [dict(code=k,level='error' if k in ERRORS else 'warning',message=m,
                 key=[c.get(field) for field in KEY]) for c,k,m in audit(payload['coins'],exists)]


if __name__=='__main__':
    import sys
    with open(sys.argv[1],encoding='utf-8-sig') as file:
        report=check_payload(json.load(file))
    print(json.dumps(report,ensure_ascii=False,indent=2))
    sys.exit(int(any(row['level']=='error' for row in report)))

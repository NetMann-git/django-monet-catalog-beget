"""Read-only views of current and previous large recognition checks."""
import json
import hashlib
from functools import lru_cache
from urllib.parse import urlencode

from django.core.paginator import Paginator

from . import euro_scale as scale


def summary(uid,key):
    with scale.database(scale.path_for(uid,key)) as db:
        job = dict(db.execute('SELECT * FROM job').fetchone())
        done = db.execute('SELECT count(*) FROM frames').fetchone()[0]
    cfg = json.loads(job['config'])
    amount = cfg['amount']
    count = len(json.loads(job['plan'] or '[]'))
    total = count*amount
    return dict(real=cfg.get("real"),direct=cfg.get("direct"),seed=cfg.get("seed"),geometry=cfg.get('geometry'),experiment=cfg.get('experiment'),known=cfg.get('known',False),from380=cfg.get('from380',False),
                pair='381 → 394' if cfg.get('geometry') else '388 · Влияние нейросети' if cfg.get('experiment') else '380 → 381' if cfg.get('known') else '378 → 380',
                before='381' if cfg.get('geometry') else '380' if cfg.get('known') else '378',after='394' if cfg.get('geometry') else '381' if cfg.get('known') else '380',
                key=key,source=cfg.get('source'),date=job['created'],done=done,total=total,amount=amount,sources=len(set(json.loads(job['plan']))) if cfg.get('real') and job['plan'] else count,
                finished=bool(total and done==total),message=job['message'],pause=job['pause'],
                limit=cfg['limit'],kind=scale.KINDS[cfg['kind']],units=cfg['units'])


def listing(uid):
    paths = sorted(scale.folder(uid).glob('*.sqlite3'),key=lambda p:p.stat().st_mtime,reverse=True)
    return [summary(uid,p.stem) for p in paths if not p.is_symlink() and scale.re.fullmatch('[a-f0-9]{32}',p.stem)]


def metrics(name, rows):
    count = len(rows)
    def rate(k):
        n = sum(r[k] for r in rows)
        return f'{n}/{count} · {100*n/count:.1f}%' if count else '—'
    return dict(name=name, hit=rate('hit'), near=rate('near'), unit=rate('denom'),
                ms=round(sum(r['ms'] for r in rows)/count) if count else '—')


LABELS = {1:'1 ц.',2:'2 ц.',5:'5 ц.',10:'10 ц.',20:'20 ц.',50:'50 ц.',100:'1 €',200:'2 €'}


def cents(title):
    # Legacy reports retain denomination in the first component of the title.
    import re
    match = re.match(r'^\s*(\d+)\s*(евроцент\w*|цент\w*|евро|€|ц\.)',title.strip().lower())
    if not match:
        return 0
    return int(match[1])*(100 if match[2] in ('евро','€') else 1)


def annotated(rows):
    for row in rows:
        row['actual'] = row.get('actual') or cents(row['unit'])
        title = row['answer'].split('·')
        row['predicted'] = row.get('predicted') or (cents(title[1]) if len(title)>1 else 0)
        row.setdefault('same_country',title[0].strip()==row['country'])
        if row.get('previous'):
            row['fixed'] = row['hit'] and not row['previous']['hit']
            row['lost'] = not row['hit'] and row['previous']['hit']
            row['changed'] = row['first']!=row['previous']['first']


def matrix(rows,old=False):
    from collections import Counter
    counts = Counter((r['actual'],(r['previous'] if old else r)['predicted']) for r in rows)
    return dict(name='378' if old else '380',key='before' if old else 'after',
                missing=sum(n for (a,b),n in counts.items() if a not in LABELS or b not in LABELS),
                lines=[dict(label=name,cells=[dict(a=a,b=b,n=counts[a,b],correct=a==b)
                       for b in LABELS]) for a,name in LABELS.items()])


@lru_cache(maxsize=12)
def fingerprints(path,version):
    with scale.database(path) as db:
        return {n:hashlib.sha256(blob).digest() for n,blob in db.execute('SELECT num,photo FROM frames')}


def collisions(rows,hashes):
    from collections import Counter, defaultdict
    groups = defaultdict(list)
    for r in rows:
        groups[hashes[r['num']]].append(r)
    conflicts = 0
    examples = 0
    unavoidable = 0
    for group in groups.values():
        counts = Counter(r['actual'] for r in group)
        if len(counts)>1:
            conflicts += 1
            examples += len(group)
            unavoidable += len(group)-max(counts.values())
            numbers = ', '.join(str(r['num']) for r in group)
            for r in group:
                r['duplicate'] = numbers
    return dict(groups=conflicts,examples=examples,unique=len(groups),unavoidable=unavoidable)


def comparison(rows):
    old = [r['previous'] for r in rows]
    return dict(scores=[metrics('378',old),metrics('380',rows)],
                fixed=sum(r['fixed'] for r in rows),lost=sum(r['lost'] for r in rows),
                denom_fixed=sum(r['denom'] and not r['previous']['denom'] for r in rows),
                denom_lost=sum(not r['denom'] and r['previous']['denom'] for r in rows),
                mismatch=sum(not r['baseline_match'] for r in rows))


NETWORK_NAMES = ('Без сети · 0', 'Обычный · 0,12', 'Усиленный · 0,24')


def network_report(rows):
    for row in rows:
        for name,run in zip(NETWORK_NAMES,row['modes']):
            run['name']=name
        row['differs']=len({r['first'] for r in row['modes']})>1
        row['drift']=row['first']!=row['archive']['first']
    groups=[]
    for label,subset in [('Все снимки группы',rows)]+[
            (kind,[r for r in rows if r['kind']==kind]) for kind in sorted({r['kind'] for r in rows})]:
        lines=[]
        for i,name in enumerate(NETWORK_NAMES):
            runs=[r['modes'][i] for r in subset]
            lines.append(dict(metrics(name,runs),
                fixed=sum(x['hit'] and not r['hit'] for x,r in zip(runs,subset)),
                lost=sum(not x['hit'] and r['hit'] for x,r in zip(runs,subset)),
                incomplete=sum(not x['valid'] for x in runs)))
        groups.append(dict(label=label,lines=lines))
    return dict(groups=groups,errors=sum(not r['archive']['hit'] for r in rows),
                drift=sum(r['drift'] for r in rows))


def report(uid,key,params):
    job = summary(uid,key)
    with scale.database(scale.path_for(uid,key)) as db:
        rows = [dict(json.loads(row['result']),num=row['num']) for row in
                db.execute('SELECT num,result FROM frames ORDER BY num')]
    job['done'] = len(rows)
    job['finished'] = bool(rows and len(rows)==job['total'])
    annotated(rows)
    overall = [metrics('Все снимки', rows),metrics('Контроль', [r for r in rows if r['control']])]
    fields = [('country','Страна'),('unit','Номинал'),('kind','Вид чекана'),
              ('tilt','Наклон'),('lighting','Освещение'),('quality','Качество JPEG')]
    if job['real']:
        fields=fields[:3]
        overall=overall[:1]
    tables=[]
    visible = rows
    if not job['real'] and params.get('group')=='control':
        visible = [r for r in rows if r['control']]
    extra = {}
    if job['experiment']:
        extra['network']=network_report(visible)
    elif visible:
        table = matrix(visible)
        if not job['source']:
            table['name']='394' if job['direct'] else '378'
        extra.update(labels=LABELS.values(), matrices=[table])
        if job['source']:
            extra['matrices'].insert(0,matrix(visible,True))
            result=extra['comparison']=comparison(visible)
            if job['known']:
                if job['geometry']:
                    result.update(retried=sum(bool(r['geometry']['attempts']) for r in visible),
                                  replaced=sum(r['geometry']['chosen']!='Исходный' for r in visible),
                                  archived=sum(r['archive_error'] for r in visible),
                                  rescued=sum(r['archive_error'] and r['hit'] for r in visible))
                for item,score,name in zip(extra['matrices'],result['scores'],(job['before'],job['after'])):
                    item['name']=score['name']=name
                before=sum(r['previous']['ms'] for r in visible)
                after=sum(r['ms'] for r in visible)
                if before and after:
                    result.update(ratio=f'{before/after:.2f}',delta=f'{100*(after-before)/before:+.1f}')
                if not job['from380']:
                    result['mismatch']=0
        if job['finished']:
            path = scale.path_for(uid,key)
            extra['duplicates']=collisions(visible,fingerprints(path,path.stat().st_mtime_ns))
    for field,label in fields:
        groups = {}
        for r in visible:
            groups.setdefault(r[field],[]).append(r)
        tables.append(dict(label=label,field=field,value=params.get(field),rows=[metrics(k,v) for k,v in sorted(groups.items())]))
    statuses = {'errors':'Ошибки первого места','miss':'Вне пятёрки','unit':'Ошибки номинала',
                'incomplete':'Неполное совмещение','all':'Все снимки'}
    statuses.update(country='Другая страна',wrong_unit='Та же страна, другой номинал',
                    design='Тот же номинал, другой эталон',outside='Вне отбора',duplicate='Одинаковые JPEG разных номиналов')
    if job['source']:
        statuses.update(fixed='Исправлено',lost='Новые ошибки',changed='Смена ответа',before='Ошибки '+job['before'])
    if job['experiment']:
        statuses = dict(archive='Ошибки исходного 381',errors='Ошибки обычного режима',
                        off='Ошибки без сети',boost='Ошибки усиленного режима',
                        differs='Разные ответы',drift='Расхождение с архивом',
                        fixed='Исправлено хотя бы одним режимом',lost='Новая ошибка хотя бы в одном режиме',
                        incomplete='Неполное совмещение',all='Все снимки')
    if job['geometry']:
        statuses.update(retry='Повторный поиск',replaced='Принят другой контур',historical='Ошибки архива 381')
    if job['direct']:
        statuses.pop('historical',None)
        extra.update(retried=sum(bool(r['geometry']['attempts']) for r in visible),
                     replaced=sum(r['geometry']['chosen']!='Исходный' for r in visible))
    if job['real']:
        for name in ('unit','wrong_unit','duplicate'):
            statuses.pop(name,None)
    status = params.get('status','all' if job['real'] else 'archive' if job['experiment'] else 'errors')
    if status not in statuses:
        status = 'errors'
    filtered = []
    for r in visible:
        flags = dict(all=True,errors=not r['hit'],miss=not r['near'],unit=not r['denom'],
                     incomplete=not r['valid'],country=not r['same_country'],
                     wrong_unit=r['same_country'] and not r['denom'],design=r['denom'] and not r['hit'],
                     outside=not r['position'],duplicate=r.get('duplicate'),fixed=r.get('fixed'),
                     lost=r.get('lost'),changed=r.get('changed'),before=not r.get('previous',{}).get('hit'))
        if job['experiment']:
            off,base,boost=r['modes']
            flags.update(archive=not r['archive']['hit'],off=not off['hit'],boost=not boost['hit'],
                         differs=r['differs'],drift=r['drift'],incomplete=any(not m['valid'] for m in r['modes']),
                         fixed=not base['hit'] and (off['hit'] or boost['hit']),
                         lost=base['hit'] and not (off['hit'] and boost['hit']))
        if job['geometry']:
            flags.update(retry=r['geometry']['attempts'],replaced=r['geometry']['chosen']!='Исходный',
                         historical=r.get('archive_error'))
        if not flags[status]:
            continue
        prediction = r['previous'] if r.get('previous') and params.get('matrix')=='before' else r
        if params.get('a') and str(r['actual'])!=params['a']:
            continue
        if params.get('b') and str(prediction['predicted'])!=params['b']:
            continue
        if any(params.get(f) and params[f]!=r[f] for f,_ in fields):
            continue
        if params.get('num') and str(r['num'])!=params.get('num'):
            continue
        filtered.append(r)
    query = params.copy()
    query.pop('page',None)
    return dict(**extra,scale_job=job,overall=overall,tables=tables,filters=params,statuses=statuses,status=status,
                gallery=Paginator(filtered,24 if job['experiment'] or job['geometry'] else 12).get_page(params.get('page')),query=urlencode(query),
                incomplete=sum(not r['valid'] for r in rows))

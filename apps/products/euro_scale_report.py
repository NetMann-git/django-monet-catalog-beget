"""Read-only views of current and previous large recognition checks."""
import json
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
    return dict(key=key,date=job['created'],done=done,total=total,amount=amount,sources=count,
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


def report(uid,key,params):
    job = summary(uid,key)
    with scale.database(scale.path_for(uid,key)) as db:
        rows = [dict(json.loads(row['result']),num=row['num']) for row in
                db.execute('SELECT num,result FROM frames ORDER BY num')]
    job['done'] = len(rows)
    job['finished'] = bool(rows and len(rows)==job['total'])
    overall = [metrics('Все снимки', rows),metrics('Контроль', [r for r in rows if r['control']])]
    fields = [('country','Страна'),('unit','Номинал'),('kind','Вид чекана'),
              ('tilt','Наклон'),('lighting','Освещение'),('quality','Качество JPEG')]
    tables=[]
    visible = rows
    if params.get('group')=='control':
        visible = [r for r in rows if r['control']]
    for field,label in fields:
        groups = {}
        for r in visible:
            groups.setdefault(r[field],[]).append(r)
        tables.append(dict(label=label,field=field,value=params.get(field),rows=[metrics(k,v) for k,v in sorted(groups.items())]))
    statuses = {'errors':'Ошибки первого места','miss':'Вне пятёрки','unit':'Ошибки номинала',
                'incomplete':'Неполное совмещение','all':'Все снимки'}
    status = params.get('status','errors')
    if status not in statuses:
        status = 'errors'
    filtered = []
    for r in visible:
        if status!='all' and r[dict(errors='hit',miss='near',unit='denom',incomplete='valid')[status]]:
            continue
        if any(params.get(f) and params[f]!=r[f] for f,_ in fields):
            continue
        if params.get('num') and str(r['num'])!=params.get('num'):
            continue
        filtered.append(r)
    query = params.copy()
    query.pop('page',None)
    return dict(scale_job=job,overall=overall,tables=tables,filters=params,statuses=statuses,status=status,
                gallery=Paginator(filtered,12).get_page(params.get('page')),query=urlencode(query),
                incomplete=sum(not r['valid'] for r in rows))

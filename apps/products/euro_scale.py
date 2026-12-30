"""Private local benchmarks. One SQLite transaction per completed frame."""
import base64
import hashlib
import io
import json
import logging
import math
import re
import sqlite3
import time
import uuid
from collections import defaultdict, deque
from contextlib import closing, contextmanager
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote, urlencode

from django.conf import settings
from django.core.files import locks
from django.core.management import CommandError
from django.core.paginator import Paginator
from django.http import Http404, HttpResponse
from django.utils import timezone
from PIL import Image, ImageOps

from . import euro_variants as variants
from .euro_training_history import directory

UNITS = (1, 2, 5, 10, 20, 50, 100, 200)
KINDS = {'all': 'Оба вида', 'regular': 'Регулярный чекан', 'jubilee': 'Юбилейные монеты'}
LIMITS = (12, 50, 100, 200, 0)
AMOUNTS = (2, 6, 12)
logger = logging.getLogger(__name__)


def folder(uid):
    return directory(uid) / 'scale379'


def path_for(uid, key):
    if not re.fullmatch('[a-f0-9]{32}', key):
        raise Http404
    path = folder(uid) / (key + '.sqlite3')
    if not path.is_file() or path.is_symlink():
        raise Http404
    return path


@contextmanager
def database(path):
    with closing(sqlite3.connect(path, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        yield db


def options(post):
    try:
        limit, amount = int(post['limit']), int(post['amount'])
        kind = post['kind']
        units = sorted(set(map(int, post.getlist('units'))))
        if limit not in LIMITS or amount not in AMOUNTS or kind not in KINDS or not set(units)<=set(UNITS):
            raise ValueError
        return dict(limit=limit, amount=amount, kind=kind, units=units or list(UNITS))
    except (ValueError, KeyError, TypeError):
        raise CommandError('Проверьте параметры масштабной проверки.') from None


def direct_start(uid):
    return start(uid, dict(direct=True, geometry=True, known=True, seed=uuid.uuid4().hex,
                           amount=6, limit=0, kind='all', units=list(UNITS)))


def previous_images(uid):
    """Stream JPEGs once, including completed frames of a paused run."""
    from zipfile import ZipFile
    seen = set()
    archive = variants.dataset(uid)
    if archive.is_file():
        with ZipFile(archive) as z:
            for name in z.namelist():
                if name.lower().endswith(('.jpg', '.jpeg')):
                    seen.add(hashlib.sha256(z.read(name)).digest())
    for path in folder(uid).glob('*.sqlite3'):
        if path.is_symlink() or not re.fullmatch('[a-f0-9]{32}', path.stem):
            continue
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True)) as db:
            for photo, in db.execute('SELECT photo FROM frames'):
                seen.add(hashlib.sha256(photo).digest())
    return seen


def fresh_frame(coin, seed, target, n, seen):
    for attempt in range(12):
        token = f'{seed}/{target}/{n}/{attempt}'.encode()
        key = int.from_bytes(hashlib.sha256(token).digest()[:16], 'big')
        # Preserve all six lighting profiles, vary their order and the rotation.
        variant = n + int(seed[:8], 16) % 6 + 6 * (key % 60)
        blob, params = variants.render(coin, key, variant)
        digest = hashlib.sha256(blob).digest()
        if digest not in seen:
            seen.add(digest)
            params.update(seed=str(key), variant=variant)
            return blob, params
    raise CommandError('Не удалось создать уникальный JPEG. Проверка приостановлена.')


def start(uid, config):
    root = folder(uid)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = uuid.uuid4().hex
    with database(root / (key+'.sqlite3')) as db, db:
        db.executescript("""
          CREATE TABLE job (created TEXT, config TEXT, plan TEXT, fingerprint TEXT,
                            pause INTEGER DEFAULT 0, message TEXT DEFAULT '');
          CREATE TABLE frames (num INTEGER PRIMARY KEY, result TEXT, photo BLOB);
          CREATE TABLE thumbs (idx INTEGER PRIMARY KEY, picture BLOB);
        """)
        db.execute('INSERT INTO job(created,config) VALUES(?,?)',
                   (timezone.localtime().strftime('%d.%m.%Y %H:%M:%S'),json.dumps(config)))
    return key


def pause(uid,key,value=True):
    with database(path_for(uid,key)) as db, db:
        db.execute('UPDATE job SET pause=?',(int(value),))


def catalog():
    root = Path(settings.MEDIA_ROOT).resolve()
    index = root / 'euro-faces-v1.json'
    if not index.is_file():
        raise CommandError('Нет локального индекса. Выполните build_euro_index.')
    raw = index.read_bytes()
    signature = hashlib.sha256(raw)
    js = Path(__file__).parent / 'static/products/js'
    for name in ('network','match','metal','register','capture'):
        signature.update((js / f'euro-{name}.js').read_bytes())
    for path in (Path(settings.BASE_DIR)/'tools/euro_bench.js', Path(variants.__file__), Path(__file__)):
        signature.update(path.read_bytes())
    seen, refs, files = set(), [], []
    for r in json.loads(raw):
        identity = (r['signature'],r['unit'])
        if identity in seen:
            continue
        seen.add(identity)
        prefix = settings.MEDIA_URL
        path = (root / unquote(r['url'][len(prefix):])).resolve()
        if (not r['url'].startswith(prefix) or not path.is_relative_to(root) or
                not path.is_file() or path.suffix.lower() not in ('.jpg','.jpeg','.png','.webp')
                or path.stat().st_size>16000000):
            raise CommandError(f"Недоступно фото каталога для {r['name']} · {r['title']}. Проверьте media.")
        signature.update(hashlib.sha256(path.read_bytes()).digest())
        files.append(path)
        refs.append(r)
    if len(refs)<2:
        raise CommandError('В индексе недостаточно эталонов.')
    return refs,files,signature.hexdigest()


def choose(refs,config):
    # Cycle denominations, then countries within each denomination.
    groups = defaultdict(lambda: defaultdict(list))
    for i,r in enumerate(refs):
        kind = 'jubilee' if r['jubilee'] else 'regular'
        if int(r['unit']) in config['units'] and config['kind'] in ('all',kind):
            groups[int(r['unit'])][r['country']].append(i)
    queues = []
    for unit in sorted(groups):
        countries = groups[unit]
        queue = deque()
        for ids in countries.values():
            ids.sort(key=lambda i:variants.checksum(refs[i]['signature'].encode()))
        while any(countries.values()):
            for name in sorted(countries):
                if countries[name]:
                    queue.append(countries[name].pop())
        queues.append(queue)
    plan = []
    while any(queues):
        for queue in queues:
            if queue:
                plan.append(queue.popleft())
                if len(plan)==config['limit']:
                    return plan
    if not plan:
        raise CommandError('По выбранным номиналам и виду чекана нет эталонов.')
    return plan


@contextmanager
def engine(refs, files, mode='scale'):
    from tools import retrain_euro_network as bench
    model = bench.validate(json.loads(bench.WEIGHTS.read_text('utf8').split('window.euroWeights = ',1)[-1].strip().removesuffix(';')))
    with bench.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(offline=True)
        bench.prepare(page,model,refs)
        if mode=='geometry394':
            page.add_script_tag(content=(bench.JS/'coin-geometry.js').read_text('utf8'))

        @lru_cache(maxsize=48)
        def photo(i):
            path = files[i]
            fmt = {'.png':'png','.webp':'webp'}.get(path.suffix.lower(),'jpeg')
            return 'data:image/'+fmt+';base64,'+base64.b64encode(path.read_bytes()).decode()

        page.expose_function('referenceData',photo)
        def recognize(blob,unit=None,reverse=False):
            args=[base64.b64encode(blob).decode(),None,[model],True]
            if mode=='geometry394':
                result=page.evaluate('a=>measure(a)',args+[mode,unit])
                if any(int(refs[i]['unit'])!=unit for i in result['order']+result['previous']):
                    raise CommandError('Ответ другого номинала.')
                return result
            if mode=='network388':
                # Rotate all six permutations. Never send the expected ID to the browser.
                import itertools
                order = list(itertools.permutations((0, 1, 2)))[reverse % 6]
                result = [None]*3
                for pos in order:
                    result[pos] = page.evaluate('a=>measure(a)',args+[mode,unit,(0,.12,.24)[pos]])
                return result
            if mode!='unit381':
                return page.evaluate('a=>measure(a)',args+[mode])
            # Only the second search gets the value the visitor would select.
            runs = {}
            for name in (('fixed381','base381') if reverse else ('base381','fixed381')):
                runs[name]=page.evaluate('a=>measure(a)',args+[name,unit if name=='fixed381' else None])
            known,base=runs['fixed381'],runs['base381']
            if not known['order'] or any(int(refs[i]['unit'])!=unit for i in known['order']):
                raise CommandError('Обнаружен ответ другого номинала.')
            return dict(known,previous=base['order'],old_ms=base['ms'],candidates=[],
                        reason='Выбран номинал · поиск только среди его эталонов')
        yield recognize
        browser.close()


def thumbnail(path):
    with Image.open(path) as src:
        im = ImageOps.exif_transpose(src).convert('RGB')
    im.thumbnail((330,330))
    buf = io.BytesIO()
    im.save(buf,'JPEG',quality=90)
    return buf.getvalue()


def evaluate(db, config, plan, refs, files, recognize, progress, seen=None):
    amount = config['amount']
    total = len(plan)*amount
    done = db.execute('SELECT count(*) FROM frames').fetchone()[0]
    last = None
    clock = time.monotonic()
    for pos in range(done,total):
        if db.execute('SELECT pause FROM job').fetchone()[0]:
            return
        target,n = plan[pos//amount],pos%amount
        r = refs[target]
        sig = variants.checksum(r['signature'].encode())
        begin = time.monotonic()
        if target != last:
            if variants.sample(files[target]) != r['signature']:
                raise CommandError('Фото не соответствует индексу. Проверьте локальный каталог.')
            coin = variants.face(files[target],int(r['unit'])==20)
            last = target
        if config.get('direct'):
            blob,params = fresh_frame(coin,config['seed'],target,n,seen)
            result = recognize(blob,int(r['unit']))
            result.pop('previous',None)
            result.pop('old_ms',None)
            result.update(actual=int(r['unit']),predicted=int(r['unit']))
        else:
            blob,params = variants.render(coin,int(sig[:16],16),n)
            result = recognize(blob)
        order = result.pop('order')
        first = order[0]
        angle = math.degrees(math.acos(params['tilt']))
        row = dict(result, target=target, first=first, title=r['name']+' · '+r['title'],
                   answer=refs[first]['name']+' · '+refs[first]['title'],country=r['name'],
                   unit=r['label'], kind=KINDS['jubilee' if r['jubilee'] else 'regular'],
                   tilt='До 15°' if angle<15 else '15–29°' if angle<30 else 'От 30°',
                   lighting='С бликом' if params['background'] in (2,4,5) else 'Без блика',
                   quality='JPEG '+str(params['quality']),control=int(sig,16)%5==0,
                   position=order.index(target)+1 if target in order else None,
                   hit=target==first,near=target in order[:5],denom=refs[first]['unit']==r['unit'],
                   params=params,seconds=time.monotonic()-begin)
        with db:
            for i in {target,first}:
                if not db.execute('SELECT 1 FROM thumbs WHERE idx=?',(i,)).fetchone():
                    db.execute('INSERT INTO thumbs VALUES(?,?)',(i,thumbnail(files[i])))
            db.execute('INSERT INTO frames VALUES(?,?,?)',(pos+1,json.dumps(row,ensure_ascii=False),blob))
        remaining = round((time.monotonic()-clock)/(pos+1-done)*(total-pos-1))
        progress(pos+1,total,remaining)


def compare_start(uid,source,known=False):
    with database(path_for(uid,source)) as db:
        job = db.execute('SELECT * FROM job').fetchone()
        cfg = json.loads(job['config'])
        plan = json.loads(job['plan'] or '[]')
        count = db.execute('SELECT COUNT(*) FROM frames').fetchone()[0]
        if (cfg.get('source') and not known) or cfg.get('known') or not plan or count!=len(plan)*cfg['amount']:
            raise CommandError('Выберите завершённую проверку 379 или для сравнения с 381 также подойдёт отчёт 380.')
    return start(uid,dict(cfg,source=source,known=known,from380=bool(cfg.get('source'))))


def geometry_start(uid,source):
    with database(path_for(uid,source)) as db:
        job=db.execute('SELECT * FROM job').fetchone()
        cfg=json.loads(job['config'])
        total=len(json.loads(job['plan'] or '[]'))*cfg['amount']
        if (not cfg.get('known') or cfg.get('geometry') or not total or
                db.execute('SELECT count(*) FROM frames').fetchone()[0]!=total):
            raise CommandError('Выберите завершённый отчёт 381 или 388.')
    return start(uid,dict(cfg,source=source,geometry=True,experiment=False,from380=True))


def network_start(uid,source):
    with database(path_for(uid,source)) as db:
        job = db.execute('SELECT * FROM job').fetchone()
        cfg = json.loads(job['config'])
        total = len(json.loads(job['plan'] or '[]'))*cfg['amount']
        if (cfg.get('geometry') or not cfg.get('known') or cfg.get('experiment') or not total or
                db.execute('SELECT count(*) FROM frames').fetchone()[0]!=total):
            raise CommandError('Выберите завершённое сравнение 380 → 381.')
    return start(uid,dict(cfg,source=source,experiment=True))


def diagnose_network(run,target,describe,refs):
    ids = run['order']
    if (not ids or len(ids)!=len(set(ids)) or len(ids)!=len(run['details']) or
            any(not 0<=i<len(refs) or refs[i]['unit']!=refs[target]['unit'] for i in ids)):
        raise CommandError('Неверные кандидаты в сравнении нейросети.')
    result = describe(ids,run['ms'])
    pos = result['position']
    pre = run['shortlist'].index(target)+1
    if result['hit']:
        reason = 'Верно'
    elif not run['ellipse']:
        reason = 'Не найден эллипс, совмещение недоступно'
    elif not pos:
        reason = 'Эталон вне первых 64 до сравнения деталей' if pre>64 else 'Эталон не вошёл в итоговый отбор'
    elif not run['valid']:
        reason = 'Неполное совмещение кандидатов'
    else:
        reason = 'Эталон уступил при ранжировании'
    return dict(result,pre=pre,valid=run['valid'],limit=run['limit'],reason=reason,
                winner=run['details'][0],expected=run['details'][pos-1] if pos else None)


def check_source(source,refs):
    job = source.execute('SELECT * FROM job').fetchone()
    plan = json.loads(job['plan'])
    amount = json.loads(job['config'])['amount']
    digest = hashlib.sha256()
    count = 0
    for n,raw,blob in source.execute('SELECT num,result,photo FROM frames ORDER BY num'):
        row = json.loads(raw)
        i = row['target']
        count += 1
        if (n!=count or not 0<=i<len(refs) or i!=plan[(n-1)//amount] or
                row['title']!=refs[i]['name']+' · '+refs[i]['title'] or row['unit']!=refs[i]['label']):
            raise CommandError('Изменился порядок или состав каталога. Верните индекс исходной проверки.')
        digest.update(hashlib.sha256(blob).digest())
        digest.update(raw.encode())
    if not count or count!=len(plan)*amount:
        raise CommandError('Неполная исходная проверка.')
    return plan,digest.hexdigest()


def paired(db,source,refs,files,recognize,progress,known=False,from380=False,experiment=False):
    done = db.execute('SELECT COUNT(*) FROM frames').fetchone()[0]
    total = source.execute('SELECT COUNT(*) FROM frames').fetchone()[0]
    clock = time.monotonic()
    for num,raw,blob in source.execute('SELECT num,result,photo FROM frames WHERE num>? ORDER BY num',(done,)):
        if db.execute('SELECT pause FROM job').fetchone()[0]:
            return
        saved = json.loads(raw)
        target = saved['target']
        if experiment:
            runs = recognize(blob,int(refs[target]['unit']),num-1)
        else:
            result = recognize(blob,int(refs[target]['unit']),bool(num%2)) if known else recognize(blob)
        def describe(ids,ms):
            i = ids[0]
            return dict(first=i,answer=refs[i]['name']+' · '+refs[i]['title'],
                        predicted=int(refs[i]['unit']),position=ids.index(target)+1 if target in ids else None,
                        hit=target==i,near=target in ids[:5],denom=refs[i]['unit']==refs[target]['unit'],
                        same_country=refs[i]['country']==refs[target]['country'],ms=ms)
        if experiment:
            modes = [diagnose_network(run,target,describe,refs) for run in runs]
            new = modes[1]
            row = {k:saved[k] for k in ('target','country','unit','title','kind','tilt','lighting','quality','control','actual')}
            row.update(new,modes=modes,archive={k:saved[k] for k in ('first','answer','hit','position')},
                       photo_hash=variants.checksum(blob))
            thumbnails = {target,saved['first'],*(r['first'] for r in modes)}
        else:
            old = describe(result['previous'],result['old_ms'])
            new = describe(result['order'],result['ms'])
            row = saved.copy()
            if 'geometry' in result:
                row['geometry']=result['geometry']
                row['archive_error']=not saved.get('archive',saved)['hit']
                row.pop('modes',None)
                row.pop('archive',None)
            row.update(new)
            row.update(previous=old,actual=int(refs[target]['unit']),valid=result['valid'],limit=result['limit'],
                       baseline_match=(not known or from380) and old['answer']==saved['answer'],candidates=result['candidates'],
                       reason=result['reason'],photo_hash=variants.checksum(blob))
            thumbnails = {target,new['first'],old['first']}
        with db:
            for i in thumbnails:
                if not db.execute('SELECT 1 FROM thumbs WHERE idx=?',(i,)).fetchone():
                    db.execute('INSERT INTO thumbs VALUES(?,?)',(i,thumbnail(files[i])))
            db.execute('INSERT INTO frames VALUES(?,?,?)',(num,json.dumps(row,ensure_ascii=False),blob))
        progress(num,total,round((time.monotonic()-clock)/(num-done)*(total-num)))


def compare_run(uid,db,job,config,refs,files,fingerprint,progress):
    with database(path_for(uid,config['source'])) as source:
        source.execute('PRAGMA query_only=ON')
        plan,digest = check_source(source,refs)
        if config.get('geometry'):
            module=Path(__file__).parent/'static/products/js/coin-geometry.js'
            fingerprint+=hashlib.sha256(module.read_bytes()).hexdigest()
        fingerprint += digest
        if job['plan'] and job['fingerprint']!=fingerprint:
            raise CommandError('Изменились исходные кадры, индекс, алгоритм или веса. Начните новое сравнение.')
        with db:
            db.execute("UPDATE job SET plan=?,fingerprint=?,message=''",(json.dumps(plan),fingerprint))
        known = config.get('known',False)
        experiment = config.get('experiment',False)
        mode = 'network388' if experiment else ('unit381' if known else 'paired')
        if config.get('geometry'):
            mode='geometry394'
        with engine(refs,files,mode) as recognize:
            paired(db,source,refs,files,recognize,progress,known,config.get('from380',False),experiment)


def run(uid,key,progress):
    path = path_for(uid,key)
    with path.with_suffix('.lock').open('a+b') as handle, database(path) as db:
        if not locks.lock(handle,locks.LOCK_EX|locks.LOCK_NB):
            return
        try:
            job = db.execute('SELECT * FROM job').fetchone()
            config = json.loads(job['config'])
            refs,files,fingerprint = catalog()
            if config.get('source'):
                return compare_run(uid,db,job,config,refs,files,fingerprint,progress)
            if config.get('direct'):
                module = Path(__file__).parent/'static/products/js/coin-geometry.js'
                fingerprint += hashlib.sha256(module.read_bytes()).hexdigest()
            if job['plan']:
                if job['fingerprint']!=fingerprint:
                    raise CommandError('Изменились каталог, фото, модель или алгоритм. Верните прежнюю версию либо начните новую проверку.')
                plan = json.loads(job['plan'])
            else:
                plan = choose(refs,config)
            with db:
                db.execute("UPDATE job SET plan=?,fingerprint=?,message=''",(json.dumps(plan),fingerprint))
            if not db.execute('SELECT pause FROM job').fetchone()[0]:
                direct = config.get('direct')
                seen = previous_images(uid) if direct else None
                runner = engine(refs,files,'geometry394') if direct else engine(refs,files)
                with runner as recognize:
                    evaluate(db,config,plan,refs,files,recognize,progress,seen)
        except Exception as exc:
            logger.exception('Ошибка локальной проверки 379')
            error = str(exc) if isinstance(exc,CommandError) else 'Проверьте Chromium, numpy, локальные файлы и свободное место. Подробности в консоли Django.'
            with db:
                db.execute('UPDATE job SET message=?',(error,))
        finally:
            locks.unlock(handle)


def image(uid,key,kind,num):
    sql = {'photo':'SELECT photo FROM frames WHERE num=?','ref':'SELECT picture FROM thumbs WHERE idx=?'}
    if kind not in sql or not re.fullmatch('[0-9]{1,8}',num):
        raise Http404
    with database(path_for(uid,key)) as db:
        row = db.execute(sql[kind],(int(num),)).fetchone()
        if not row:
            raise Http404
        return HttpResponse(row[0],content_type='image/jpeg',headers={'X-Content-Type-Options':'nosniff'})

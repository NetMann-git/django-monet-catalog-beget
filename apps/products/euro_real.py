"""Private, labelled phone photographs. No training or remote transfer."""
import hashlib
import io
import json
import time
from pathlib import Path

from django.core.files import locks
from django.core.management import CommandError
from PIL import Image, ImageOps

from . import euro_scale as scale


def catalog():
    refs, files, digest = scale.catalog()
    module = Path(__file__).parent / 'static/products/js/coin-geometry.js'
    return refs, files, digest + hashlib.sha256(module.read_bytes()).hexdigest()


def choices():
    refs, _, digest = catalog()
    return dict(stamp=digest, choices=[dict(idx=i, country=r['name'], unit=int(r['unit']),
                label=r['label'], title=r['title'], url=r['url']) for i,r in enumerate(refs)])


def clean(upload, num):
    try:
        if upload.size > 20*1024**2:
            raise ValueError()
        with Image.open(upload, formats=['JPEG','PNG','WEBP']) as src:
            if src.width*src.height > 50000000 or min(src.size)<128 or getattr(src,'is_animated',False):
                raise ValueError()
            src.draft('RGB',(1800,1800))
            im = ImageOps.exif_transpose(src).convert('RGB')
            im.thumbnail((1800,1800),Image.Resampling.LANCZOS)
            im.info.clear()
            buf = io.BytesIO()
            im.save(buf,'JPEG',quality=95)
            return buf.getvalue()
    except (OSError,ValueError,SyntaxError,Image.DecompressionBombError) as exc:
        raise CommandError(f'Фото №{num}. Нужен статичный JPEG, PNG или WebP до 20 МБ и 50 Мп, обе стороны от 128 пикселей.') from exc


def create(uid, request):
    photos = request.FILES.getlist('photos')
    labels = request.POST.getlist('target')
    if not 1 <= len(photos) <= 50 or len(labels)!=len(photos) or sum(f.size for f in photos)>250*1024**2:
        raise CommandError('Выберите от 1 до 50 снимков общим размером до 250 МБ и укажите все ответы.')
    refs, _, stamp = catalog()
    if stamp != request.POST.get('stamp'):
        raise CommandError('Каталог или алгоритм изменился. Обновите страницу.')
    if any(not x.isascii() or not x.isdigit() or len(x)>7 or int(x)>=len(refs) for x in labels):
        raise CommandError('Проверьте выбранные эталоны.')
    plan = list(map(int,labels))
    key = scale.start(uid,dict(real=True,direct=True,geometry=True,known=True,amount=1,
                      limit=0,kind='all',units=sorted({int(refs[t]['unit']) for t in plan})))
    path = scale.path_for(uid,key)
    try:
        seen = {}
        with scale.database(path) as db, db:
            db.execute('CREATE TABLE pending (num INTEGER PRIMARY KEY, photo BLOB)')
            for num,upload in enumerate(photos,1):
                blob = clean(upload,num)
                digest = hashlib.sha256(blob).digest()
                if digest in seen:
                    raise CommandError(f'Фото №{num} повторяет №{seen[digest]}. Уберите повтор.')
                seen[digest] = num
                db.execute('INSERT INTO pending VALUES (?,?)',(num,blob))
            db.execute('UPDATE job SET plan=?,fingerprint=?',(json.dumps(plan),stamp))
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return key


def run(uid,key,progress):
    path = scale.path_for(uid,key)
    with path.with_suffix('.lock').open('a+b') as handle, scale.database(path) as db:
        if not locks.lock(handle,locks.LOCK_EX|locks.LOCK_NB):
            return
        try:
            job = db.execute('SELECT * FROM job').fetchone()
            refs, files, stamp = catalog()
            if stamp != job['fingerprint']:
                raise CommandError('Изменились каталог или алгоритм. Для продолжения верните исходную версию.')
            plan = json.loads(job['plan'])
            done = db.execute('SELECT count(*) FROM frames').fetchone()[0]
            with db:
                db.execute("UPDATE job SET message=''")
            with scale.engine(refs,files,'geometry394') as recognize:
                start = time.monotonic()
                for num,target in enumerate(plan[done:],done+1):
                    if db.execute('SELECT pause FROM job').fetchone()[0]:
                        return
                    blob = db.execute('SELECT photo FROM pending WHERE num=?',(num,)).fetchone()[0]
                    ref = refs[target]
                    unit = int(ref['unit'])
                    result = recognize(blob,unit)
                    order = result.pop('order')
                    result.pop('previous',None)
                    result.pop('old_ms',None)
                    first = order[0] if order else None
                    def title(i):
                        return refs[i]['name']+' · '+refs[i]['title']
                    row = dict(result,target=target,first=first,title=title(target),
                               answer=title(first) if order else 'Нет ответа',country=ref['name'],
                               same_country=bool(order and refs[first]['country']==ref['country']),
                               unit=ref['label'],kind=scale.KINDS['jubilee' if ref['jubilee'] else 'regular'],
                               control=False,actual=unit,predicted=unit if order else 0,denom=bool(order),
                               position=order.index(target)+1 if target in order else None,
                               hit=first==target,near=target in order[:5],best=[title(i) for i in order[:5]])
                    with db:
                        for i in {target,*order[:1]}:
                            if not db.execute('SELECT 1 FROM thumbs WHERE idx=?',(i,)).fetchone():
                                db.execute('INSERT INTO thumbs VALUES(?,?)',(i,scale.thumbnail(files[i])))
                        db.execute('INSERT INTO frames VALUES(?,?,?)',(num,json.dumps(row),blob))
                        db.execute('DELETE FROM pending WHERE num=?',(num,))
                    progress(num,len(plan),round((time.monotonic()-start)*(len(plan)-num)/(num-done)))
        except Exception as exc:
            scale.logger.exception('Проверка фото с телефона')
            with db:
                db.execute('UPDATE job SET message=?',(str(exc) if isinstance(exc,CommandError)
                           else 'Проверка остановилась. Проверьте консоль Django и продолжите.',))
        finally:
            locks.unlock(handle)

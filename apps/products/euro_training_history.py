"""Private, immutable snapshots of completed local checks."""
import base64
import hashlib
import io
import json
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import unquote, urlencode
from uuid import uuid4
from zipfile import ZipFile, BadZipFile

from PIL import Image, ImageOps
from django.conf import settings
from django.core.management import CommandError
from django.core.paginator import Paginator
from django.http import Http404, HttpResponse
from django.utils import timezone

RUN = re.compile(r'[0-9]{20}-[0-9a-f]{32}')
STATES = [('hit', 'Первое место'), ('near', 'Места 2–5'), ('miss', 'Вне пятёрки'),
          ('errors', 'Все ошибки первого места')]
CHANGES = [('up', 'Улучшилось'), ('down', 'Ухудшилось'), ('same', 'Без изменений')]


def directory(uid):
    path = (Path(settings.MOONETA_SYNC_CLIENT_DIR) / 'euro-history' / str(int(uid))).resolve()
    for root in (settings.BASE_DIR, settings.MEDIA_ROOT, settings.STATIC_ROOT):
        if root and path.is_relative_to(Path(root).resolve()):
            raise CommandError('Для истории укажите папку синхронизации вне проекта и публичных папок.')
    if 'public_html' in (part.lower() for part in path.parts):
        raise CommandError('Историю нужно хранить вне public_html.')
    return path


def rank(order, target):
    return order.index(target) + 1 if target in order else 6


def reference(out, item, number):
    entry = dict(title=item['title'], country=item['name'], unit=item['unit'], label=item['label'])
    url = item.get('url', '')
    if not url.startswith(settings.MEDIA_URL):
        return entry
    root = Path(settings.MEDIA_ROOT).resolve()
    path = (root / unquote(url[len(settings.MEDIA_URL):])).resolve()
    if not path.is_relative_to(root):
        return entry
    try:
        with Image.open(path) as img:
            face = ImageOps.exif_transpose(img).convert('RGB')
            face.thumbnail((768, 768))
            buf = io.BytesIO()
            face.save(buf, 'JPEG', quality=92)
    except (OSError, ValueError, Image.DecompressionBombError):
        return entry
    entry['image'] = f'r{number}'
    out.writestr(entry['image'], buf.getvalue())
    return entry


def save(uid, archive, output, index, summary):
    data = json.loads((output / 'report.json').read_text('utf8'))
    raw = index.read_bytes()
    if hashlib.sha256(raw).hexdigest() != data['index_sha256']:
        raise CommandError('Индекс изменился во время проверки. Повторите запуск.')
    # Same first occurrence per signature and denomination as split() in retrain_euro_network.
    unique = {}
    catalog = {}
    for item in json.loads(raw):
        unique.setdefault((item['signature'], item['unit']), item)
        catalog[item['country'], item['title'], item['jubilee']] = item
    refs = list(unique.values())
    folder = directory(uid)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    now = timezone.now()
    run = now.strftime('%Y%m%d%H%M%S%f') + '-' + uuid4().hex
    summary = dict(summary, run=run, date=timezone.localtime(now).strftime('%d.%m.%Y %H:%M:%S'),
                   model=data['baseline_sha256'], index=data['index_sha256'])
    with NamedTemporaryFile(dir=folder, delete=False) as tmp:
        pending = Path(tmp.name)
    try:
        with ZipFile(archive) as source, ZipFile(pending, 'w') as out:
            if summary.get('trained'):
                baseline = (output / 'baseline.js').read_bytes()
                candidate = (output / 'euro-network.js').read_bytes()
                if not candidate or hashlib.sha256(baseline).hexdigest() != data['baseline_sha256']:
                    raise CommandError('Не удалось проверить сохранённые веса.')
                summary['candidate'] = hashlib.sha256(candidate).hexdigest()
                out.writestr('baseline.js', baseline)
                out.writestr('euro-network.js', candidate)
                out.writestr('report.json', json.dumps(data, ensure_ascii=False), compress_type=8)
            labels = {row['file']: row for row in json.loads(source.read('labels.json'))}
            geometry = data.get('geometry', [])
            if summary.get('registration'):
                if not geometry or len(geometry)+summary['repeats'] != summary['count']:
                    raise CommandError('Проверены не все снимки.')
                summary.update(measured=len(geometry),complete=sum(g['success']==g['attempted'] and
                    g['attempted']>=2 for g in geometry),changed=sum(g['changed'] for g in geometry))
                for g in geometry:
                    g['number']=labels[g['file']]['id']
                geometry.sort(key=lambda g:int(g['number']))
            if summary.get('contour'):
                if not geometry or len(geometry) + summary['repeats'] != summary['count']:
                    raise CommandError('Несовпадение числа проверенных контуров.')
                for entry in geometry:
                    entry['number'] = labels[entry['file']]['id']
                geometry.sort(key=lambda e: int(e['number']))
                stats = []
                for key, title in [('found','Эллипс найден'), ('metal','Контур для металла'),
                                   ('samples','Измерено ≥ 185 из 210 направлений'),
                                   ('cuts','Признак семи выемок на 20 центах'),
                                   ('false','Признак семи выемок на других номиналах')]:
                    group = [e for e in geometry if key not in ('cuts','false') or
                             (int(e['unit']) == 20) == (key == 'cuts')]
                    if group:
                        def hits(side):
                            return sum(e[side]['samples'] >= 185 if key == 'samples' else
                                       bool(e[side]['cuts' if key == 'false' else key]) for e in group)
                        stats.append(dict(title=title, old=hits('old'), new=hits('new'), mid=hits('mid') if summary.get('joint') else None, n=len(group)))
                if summary.get('edge'):
                    for unit in (10,20,50):
                        group = [e for e in geometry if int(e['unit']) == unit]
                        if group:
                            stats.append(dict(title=f'Семь выемок · {unit} ц.',
                                old=sum(e['old']['cuts'] for e in group),
                                mid=sum(e['mid']['cuts'] for e in group) if summary.get('joint') else None,
                                new=sum(e['new']['cuts'] for e in group),n=len(group)))
                summary['stats'] = stats
                summary['measured'] = len(geometry)
            photos, faces = [], {}
            records = data['control']
            if summary.get('wide'):
                records = sorted(records + data['outside'], key=lambda r:int(labels[r['file']]['id']))
                if len(records) != len(geometry):
                    raise CommandError('Галерея не соответствует набору.')
            for i, row in enumerate(records):
                target = row['target']
                if summary.get('trained'):
                    before, after = row['before'], row['after']
                else:
                    before, after = row['raw'], row['before']
                label = labels[row['file']]
                expected = catalog[label['country'], label['title'], str(label['category']) == '2']
                for item in (expected, refs[before[0]], refs[after[0]]):
                    if item['id'] not in faces:
                        faces[item['id']] = reference(out, item, len(faces))
                a, b = rank(before, target), rank(after, target)
                image = f'p{i}'
                out.writestr(image, source.read(row['file']))
                registration = row.get('registration')
                if registration:
                    images = list(registration['matches'])
                    if summary.get('multi'):
                        images.append(registration['forced'])
                    for j,match in enumerate(images):
                        for k,field in enumerate(('aligned','reference','map')):
                            if field in match:
                                key=f'a{i*27+j*3+k}'
                                out.writestr(key,base64.b64decode(match[field],validate=True))
                                match[field]=key
                photos.append(dict(image=image, registration=registration, versions=row.get("versions"), saved=row.get("saved"), candidates=row.get("candidates"), positions=row.get("positions"), metal=row.get("metal",""), number=label['id'], expected=expected['id'],
                                   first=expected['id'] if b == 1 else refs[after[0]]['id'],
                                   previous=expected['id'] if a == 1 else refs[before[0]]['id'],
                                   a=a, b=b, status='hit' if b == 1 else 'miss' if b == 6 else 'near',
                                   change='up' if b < a else 'down' if b > a else 'same'))
            out.writestr('summary', json.dumps(summary))
            out.writestr('gallery', json.dumps(dict(photos=photos, faces=faces, geometry=geometry)), compress_type=8)
        pending.replace(folder / (run + '.zip'))
    finally:
        pending.unlink(missing_ok=True)


def selected_file(uid, run):
    if not RUN.fullmatch(run):
        raise Http404
    path = directory(uid) / (run + '.zip')
    if not path.is_file() or path.is_symlink():
        raise Http404
    return path


def image(uid, run, name, prepared=False):
    if not re.fullmatch('[rpa][0-9]{1,6}', name):
        raise Http404
    try:
        with ZipFile(selected_file(uid, run)) as z:
            if prepared:
                from .euro_border import neutralize
                if not name.startswith('p'):
                    raise Http404
                buf = io.BytesIO()
                with Image.open(io.BytesIO(z.read(name))) as src:
                    neutralize(src.convert('RGB')).save(buf, 'PNG')
                return HttpResponse(buf.getvalue(), content_type='image/png')
            return HttpResponse(z.read(name), content_type='image/jpeg', headers={'X-Content-Type-Options': 'nosniff'})
    except (KeyError, OSError, BadZipFile):
        raise Http404


def wide_stats(geometry, multi=False):
    tables = []
    for title, group in [('Все снимки', geometry), ('Только контроль', [g for g in geometry if g['control']])]:
        if not group:
            continue
        rows = []
        for limit in ((377,378) if multi else (8, 16, 32, 64, None)):
            stages = [next(p for p in g['passes'] if p['limit'] == (limit or g['chosen'])) for g in group]
            totals = [sum(bool(p[field]) for p in stages) for field in ('position', 'hit', 'near', 'unit')]
            cells = [f'{n}/{len(group)} · {100*n/len(group):.1f}%' for n in totals]
            baseline = [g['passes'][0]['hit'] for g in group]
            rows.append(dict(limit=limit or 'Авто', cells=cells,
                fixed=sum(p['hit'] and not b for p,b in zip(stages,baseline)),
                lost=sum(b and not p['hit'] for p,b in zip(stages,baseline)),
                complete=sum(p['valid'] for p in stages),
                ms=round(sum(p['time'] for p in stages)/len(group))))
        tables.append(dict(title=title, size=len(group), rows=rows))
    return tables


def ranking_stats(geometry):
    tables = []
    for title, group in [('Все снимки', geometry), ('Только контроль', [g for g in geometry if g['control']])]:
        rows = []
        for key, label in [('original', '375'), ('uncapped', 'Без ограничения'),
                           ('adaptive', 'По сходству'), ('margin', '376 · с учётом отрыва')]:
            values = [g['metrics'][key] for g in group]
            totals = [sum(v[field] for v in values) for field in ('hit', 'near', 'unit')]
            cells = [f'{n}/{len(group)} · {100*n/len(group):.1f}%' if group else '—' for n in totals]
            base = [g['metrics']['original'] for g in group]
            rows.append(dict(title=label, cells=cells, selected=key == 'margin',
                             fixed=sum(v['hit'] and not b['hit'] for v,b in zip(values,base)),
                             lost=sum(b['hit'] and not v['hit'] for v,b in zip(values,base))))
        tables.append(dict(title=title, size=len(group), rows=rows))
    return tables


def gallery(uid, params):
    history = []
    for path in sorted(directory(uid).glob('*.zip'), reverse=True):
        if path.is_symlink() or not RUN.fullmatch(path.stem):
            continue
        try:
            with ZipFile(path) as z:
                history.append(json.loads(z.read('summary')))
        except (OSError, ValueError, KeyError, BadZipFile):
            continue
    if not history:
        return {}
    run = params.get('run') or history[0]['run']
    with ZipFile(selected_file(uid, run)) as z:
        current = json.loads(z.read('summary'))
        items = json.loads(z.read('gallery'))
    if current.get('wide'):
        current['wide_tables'] = wide_stats(items['geometry'], current.get('multi'))
        current['limits'] = ['377','378'] if current.get('multi') else ['8','16','32','64']
    if current.get('multi'):
        measurements = {}
        complete = 0
        for photo in items['photos']:
            record = photo['registration']
            complete += int('similarity' in record['forced'])
            for method in record['methods']:
                measurements.setdefault(method['name'], []).append(method['position'])
        current['forced_count'] = complete
        current['methods'] = [
            dict(name=name, count=len(values), hits=[sum(v<=n for v in values) for n in (8,16,32,64)])
            for name,values in measurements.items()]
    if current.get('ranking'):
        current['tables'] = ranking_stats(items['geometry'])
        current['reused'] = sum(g['reused'] for g in items['geometry'])
    if current.get('trained') or current.get('registration'):
        current['corrected'] = sum(r['a'] != 1 and r['b'] == 1 for r in items['photos'])
        current['lost'] = sum(r['a'] == 1 and r['b'] != 1 for r in items['photos'])
        current['unchanged'] = len(items['photos']) - current['corrected'] - current['lost']
    matches, countries, units = [], set(), {}
    for row in items['photos']:
        for key in ('expected', 'first', 'previous'):
            row[key] = items['faces'][str(row[key])]
        face = row['expected']
        countries.add(face['country'])
        units[face['unit']] = face['label']
        if current.get('wide'):
            reg = row['registration']
            if params.get('group') in ('control','other') and reg['control'] != (params['group']=='control'):
                continue
            if params.get('photo') and str(row['number']) != params['photo'].strip():
                continue
            reg['selected'] = next(p for p in reg['passes'] if p['limit']==reg['chosen'])
            missing = {str(p['limit']) for p in reg['passes'] if not p['position']}
            if params.get('cut') and params['cut'] not in missing:
                continue
        status = params.get('status')
        if status and not (row['status'] == status or (status == 'errors' and row['b'] > 1)):
            continue
        if params.get('change') and params['change'] != row['change']:
            continue
        if params.get('country') and params['country'] != face['country']:
            continue
        if params.get('unit') and params['unit'] != str(face['unit']):
            continue
        matches.append(row)
    query = params.copy()
    query.pop('page', None)
    query['run'] = run
    return dict(history=history, geometry=items.get('geometry',[]), job=current, filters=params, states=STATES, changes=CHANGES,
                countries=sorted(countries), units=[(str(k), units[k]) for k in sorted(units)],
                page=Paginator(matches, 12).get_page(params.get('page')), query=urlencode(query))

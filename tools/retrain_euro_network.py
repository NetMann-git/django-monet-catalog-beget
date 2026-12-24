"""Offline fine-tuning of the MOONeta pair classifier from a trusted step 362 export."""
import argparse
from urllib.parse import unquote
import base64
import hashlib
import io
import json
from pathlib import Path
import re
import sys
from zipfile import ZipFile, BadZipFile

import numpy as np
from PIL import Image
from playwright.sync_api import sync_playwright, Error

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from apps.products.euro_border import neutralize

JS = HERE.parent / 'apps/products/static/products/js'
WEIGHTS = JS / 'euro-network.js'
SHAPES = dict(mean=(20,), std=(20,), w=(16, 20), b=(16,), v=(16,), c=(1,))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def validate(model):
    for key, shape in SHAPES.items():
        a = np.asarray(model[key], dtype=float)
        if a.shape != shape or not np.isfinite(a).all() or (key == 'std' and a.min() <= 0):
            raise ValueError('Неверные веса ' + key)
    if model['version'] != 1:
        raise ValueError('Нужны веса версии 1')
    return model


def fit(model, samples):
    # One positive and four hard negatives per query. Balance both classes.
    x = (np.asarray(samples, dtype=float).reshape(-1, 20) - model['mean']) / model['std']
    y = (np.arange(len(x)) % 5 == 0).astype(float)
    if not np.isfinite(x).all():
        raise ValueError('Повреждены признаки')
    keys = 'wbvc'
    initial = [np.array(model[k], dtype=float) for k in keys]
    params = [p.copy() for p in initial]
    for _ in range(40):
        w, b, v, c = params
        hidden = np.tanh(x @ w.T + b)
        prob = 1 / (1 + np.exp(-np.clip(hidden @ v + c, -40, 40)))
        delta = (prob - y) * np.where(y, .5, .125) / len(samples)
        dz = delta[:, None] * v * (1 - hidden**2)
        grads = (dz.T @ x, dz.sum(0), hidden.T @ delta, delta.sum())
        for p, original, grad in zip(params, initial, grads):
            p -= .025 * (grad + .1 * (p - original))
    return validate({**model, **{k: p.tolist() for k, p in zip(keys, params)}})


def read_member(z, name, limit):
    if name not in z.namelist() or not 0 < z.getinfo(name).file_size <= limit:
        raise ValueError('Проверьте размер и наличие ' + name)
    return z.read(name)


def split(z, rows, check_only=False, catalog=False):
    labels = json.loads(read_member(z, 'labels.json', 16_000_000))
    if not isinstance(labels, list) or len(z.namelist()) != len(set(z.namelist())):
        raise ValueError('Некорректный архив')
    lookup, vectors, ids = {}, [], {}
    for r in rows:
        sig = r['signature']
        if len(base64.b64decode(sig, validate=True)) != 1440:
            raise ValueError('Повреждён индекс')
        identity = (sig, r['unit'])
        if identity not in ids:
            ids[identity] = len(vectors)
            vectors.append(r)
        key = (r['country'], r['title'], '2' if r['jubilee'] else '1')
        lookup.setdefault(key, set()).add(ids[identity])
    if len({r['signature'] for r in vectors}) < 6:
        raise ValueError('Нужно не менее 6 разных эталонов')
    train, test, seen = [], [], {}
    for label in labels:
        name = label['file']
        if (not re.fullmatch(r'photos/[0-9]+\.jpg', name)
                or (not catalog and (label.get('consent') != 'mooneta-euro-362-v1'
                                     or label.get('approved', True) is not True))):
            raise ValueError('Проверьте согласие и формат выгрузки шага 362')
        matches = lookup.get((label['country'], label['title'], str(label['category'])), set())
        if len(matches) != 1:
            raise ValueError(f'{name}: нет однозначного соответствия в индексе. Проверьте каталог.')
        target = next(iter(matches))
        unit = re.fullmatch(r'(1|2|5|10|20|50)[\s-]*(евро|euro|(?:евро)?цент(?:а|ов)?|(?:euro)?cents?)',
                            label['denomination'].strip().casefold())
        if not unit or int(unit[1]) * (100 if unit[2] in ('евро', 'euro') else 1) != vectors[target]['unit']:
            raise ValueError('Проверьте номинал ' + name)
        blob = read_member(z, name, 2_000_000)
        with Image.open(io.BytesIO(blob), formats=['JPEG']) as photo:
            if photo.format != 'JPEG' or photo.size != (768, 768):
                raise ValueError('Нужен JPEG 768×768 ' + name)
            fingerprint = digest(photo.convert('RGB').tobytes())
        if fingerprint in seen:
            if seen[fingerprint] != target:
                raise ValueError('Одно фото размечено по-разному ' + name)
            continue
        seen[fingerprint] = target
        # A fixed bucket keeps an unchanged reference on the same side in later runs.
        group = digest(vectors[target]['signature'].encode())
        if catalog and (label.get('origin') != 'catalog-369' or label.get('signature_hash') != group):
            raise ValueError('Набор не соответствует каталогу. Создайте варианты заново.')
        (test if int(group, 16) % 5 == 0 else train).append((name, target))
    counts = [len({vectors[i]['signature'] for _, i in part}) for part in (train, test)]
    if check_only:
        if not seen:
            raise ValueError('Нет фотографий для проверки')
        return vectors, [], train + test, len(labels) - len(seen)
    if counts[0] < 2 or counts[1] < 1:
        raise ValueError(f'Недостаточно разных эталонов. Обучение {counts[0]}/2, контроль {counts[1]}/1.'
                         ' Добавьте одобренные фото других типов.')
    return vectors, train, test, len(labels) - len(seen)


def prepare(page, model, refs):
    page.set_content('<div id="em"></div><select id="em-unit"></select><input id="em-network">')
    page.evaluate('m => {window.euroWeights=m}', model)
    page.add_script_tag(content=(JS / 'euro-capture.js').read_text('utf8'))
    page.add_script_tag(content=(JS / 'euro-metal.js').read_text('utf8'))
    page.add_script_tag(content=(JS / 'euro-register.js').read_text('utf8'))
    code = (JS / 'euro-match.js').read_text('utf8')
    marker = '  function confidence(scores)'
    normalization = 'for(let j=0;j<inputs.length;j++)'
    for token in (marker, 'function neuralScore(item)', normalization):
        if code.count(token) != 1:
            raise ValueError('Изменился код определителя. Проверьте совместимость.')
    code = code.split(marker)[0].replace('function neuralScore(item)', 'function neuralScore(item, raw=false)')
    code = code.replace(normalization, 'if(raw) return Array.from(inputs);\n    ' + normalization)
    page.add_script_tag(content=code + (HERE / 'euro_bench.js').read_text('utf8') + '\n})();')
    page.evaluate('s=>loadFaces(s)', [[r['signature'], r['unit'], r['country'], r['title']] for r in refs])


def saved_registrations(path, model, index, refs):
    """Reuse only complete 375 snapshots from the same model and ordered index."""
    try:
        with ZipFile(path) as old:
            meta = json.loads(old.read('summary'))
            if (not meta.get('registration') or meta.get('ranking') or meta.get('wide') or
                    meta['model'] != model or meta['index'] != index):
                return {}
            cache = {}
            for row in json.loads(old.read('gallery'))['photos']:
                result = row['registration']
                matches = result['matches']
                if len(matches) != min(8,len(refs)) or any(m.get('unavailable') for m in matches):
                    continue
                if sorted(m['place'] for m in matches) != list(range(1,len(matches)+1)):
                    continue
                for m in matches:
                    if m['title'] != refs[m['id']]['title']:
                        return {}
                    for key in ('aligned','reference','map'):
                        m[key] = base64.b64encode(old.read(m[key])).decode()
                cache[digest(old.read(row['image']))] = result
            return cache
    except (OSError,BadZipFile,ValueError,TypeError,KeyError,IndexError):
        return {}


def compare_ranks(page,result,info,refs,target):
    matches = result['matches']
    clean = [{k:m.get(k) for k in ('id','place','base','similarity','unavailable')} for m in matches]
    scoring = page.evaluate('rows=>window.euroRank376(rows)',clean)
    baseline = result['after']
    metrics = {}
    for key,order in scoring['orders'].items():
        ids = order[:5] or baseline
        if key=='original' and ids != baseline:
            raise ValueError('Не совпал исходный порядок 375')
        metrics[key] = dict(hit=ids[0]==target,near=target in ids,
                            unit=refs[ids[0]]['unit']==refs[target]['unit'],
                            first=ids[0],position=order.index(target)+1 if target in order else None)
    info.update(metrics=metrics, best=scoring['best'], gap=scoring['gap'],
                effective=scoring['effective'], valid=scoring['valid'])
    for match,points in zip(matches,scoring['rows']):
        match.update(points=points['points'],ranks=points['ranks'])
    result.update(before=baseline,after=scoring['orders']['margin'][:5] or baseline,
                  old=result['place'],place=metrics['margin']['position'] or result['place'],
                  weights={k:scoring[k] for k in ('valid','best','gap','weight','effective')})
    matches.sort(key=lambda m:m['ranks']['margin'])
    info['candidates']=[{k:m.get(k) for k in ('title','country','unit','place','similarity','base',
                                              'points','ranks','correct')} for m in matches]


def run(args):
    out = args.output.resolve()
    if out.exists() or out.is_relative_to(HERE.parent):
        raise ValueError('Укажите новую папку вне проекта')
    original = WEIGHTS.read_bytes()
    model = validate(json.loads(original.decode().split('window.euroWeights = ', 1)[-1].strip().removesuffix(';')))
    index = args.index.read_bytes()
    with ZipFile(args.archive) as z, sync_playwright() as pw:
        refs, train, test, duplicates = split(z, json.loads(index), args.check_only, args.catalog)
        geometry = []
        edge = args.compare_edge
        before_mode, after_mode = ('372','373') if edge else ('old','new')
        if args.compare_contour or args.compare_register:
            args.compare_metal = True
            extra = train
        if args.compare_metal:
            train = []
        print(f'Обучение {len(train)}, контроль {len(test)}, повторы {duplicates}', flush=True)
        browser = pw.chromium.launch(executable_path=args.browser)
        page = browser.new_page(offline=True)
        prepare(page, model, refs)
        if args.compare_register:
            root = args.index.resolve().parent
            def reference_data(number):
                url = refs[number]['url']
                if not url.startswith('/media/'):
                    return ''
                path = (root / unquote(url[7:])).resolve()
                if not path.is_relative_to(root) or path.suffix.lower() not in ('.png','.jpg','.jpeg','.webp'):
                    return ''
                try:
                    if path.stat().st_size > 16000000:
                        return ''
                    fmt = {'.png':'png','.webp':'webp'}.get(path.suffix.lower(),'jpeg')
                    return 'data:image/'+fmt+';base64,'+base64.b64encode(path.read_bytes()).decode()
                except OSError:
                    return ''
            page.expose_function('referenceData',reference_data)

        def measure(name, target, weights=None, raw=False, mode=None):
            print(name, flush=True)
            blob = z.read(name)
            if not raw:
                with Image.open(io.BytesIO(blob)) as img:
                    buf = io.BytesIO()
                    neutralize(img.convert('RGB')).save(buf, 'PNG')
                    blob = buf.getvalue()
            data = base64.b64encode(blob).decode()
            return page.evaluate('args=>measure(args)', [data, target, weights, args.compare_metal, mode])

        candidate = fit(model, [measure(*pair) for pair in train]) if train else None
        details = []
        if args.compare_contour:
            for name, target in extra:
                if args.compare_joint:
                    a,m,b = measure(name,target,raw=True,mode='joint')
                    geometry.append(dict(file=name,control=False,unit=refs[target]['unit'],old=a,mid=m,new=b))
                    continue
                geometry.append(dict(file=name, control=False, unit=refs[target]['unit'],
                    old=measure(name,target,raw=edge,mode=before_mode), new=measure(name,target,raw=True,mode=after_mode)))
        outside = []
        if args.compare_wide:
            for control, group in ((True,test),(False,extra)):
                for name,target in group:
                    result = measure(name,target,[model],raw=True,mode='multi' if args.compare_multi else 'wide')
                    passes = result['passes']
                    for stage in passes:
                        ids = stage.pop('ids')
                        first = refs[ids[0]]
                        stage.update(position=ids.index(target)+1 if target in ids else None,
                                     hit=ids[0]==target, near=target in ids[:5],
                                     unit=first['unit']==refs[target]['unit'],
                                     title=first['name']+' · '+first['title'], top=ids[:5])
                    chosen = next(s for s in passes if s['limit']==result['chosen'])
                    baseline = passes[0]['top']
                    for match in result['matches']:
                        ref = refs[match['id']]
                        match.update(country=ref['name'],title=ref['title'],correct=match['id']==target)
                    geometry.append(dict(file=name,control=control,attempted=passes[-1]['count'],
                                         success=passes[-1]['available'],changed=baseline[0]!=chosen['top'][0],
                                         passes=passes,chosen=result['chosen']))
                    result['control'] = control
                    (details if control else outside).append(dict(file=name,target=target,raw=baseline,
                        before=chosen['top'],after=chosen['top'],registration=result))
        elif args.compare_register:
            cache = {}
            if args.compare_ranks and args.reuse:
                cache = saved_registrations(args.reuse, digest(original), digest(index), refs)
            for control, group in ((False,extra),(True,test)):
                for name,target in group:
                    cached = cache.get(digest(z.read(name))) if control else None
                    result = cached or measure(name,target,[model],raw=True,mode='register' if control else 'audit')
                    matches = result['matches']
                    for match in matches:
                        ref = refs[match['id']]
                        match.update(title=ref['title'],country=ref['name'],unit=ref['unit'],
                                     correct=match['id']==target,total=match['base']+match['bonus'])
                    info = dict(file=name,control=control,attempted=len(matches),
                                success=sum('similarity' in m for m in matches),reused=bool(cached))
                    if args.compare_ranks:
                        compare_ranks(page,result,info,refs,target)
                    info['changed'] = result['before'][0]!=result['after'][0]
                    geometry.append(info)
                    if control:
                        details.append(dict(file=name,target=target,raw=result['before'],before=result['after'],
                                            after=result['after'],registration=result))
        for name, target in ([] if args.compare_register else test):
            if args.compare_joint:
                versions,orders,positions,saved = measure(name,target,[model]*3,raw=True,mode='joint')
                for i, entry in enumerate(versions):
                    entry['version'] = 372+i
                    entry['position'] = positions[i]
                    if [item['id'] for item in entry['top']] != orders[i]:
                        raise ValueError('Порядок ответов не соответствует диагностике')
                    expected = entry['expected']
                    if expected and abs(expected['color'] + expected['shape'] - entry['bonus']) > 1e-8:
                        raise ValueError('Бонус эталона не совпал с баллами за металл и край')
                    for item in entry['top']:
                        ref = refs[item['id']]
                        item.update(name=ref['name'],title=ref['title'],correct=item['id']==target)
                        if abs(sum(item[k] for k in ('visual','color','shape','family'))-item['total'])>1e-8:
                            raise ValueError('Баллы не соответствуют ответу')
                a,m,b = [{k:v for k,v in entry.items() if k not in ('top','expected')} for entry in versions]
                geometry.append(dict(file=name,control=True,unit=refs[target]['unit'],old=a,mid=m,new=b))
                details.append(dict(file=name,target=target,raw=orders[0],middle=orders[1],before=orders[2],
                                    after=orders[2],versions=versions,saved=saved,metal=b['hint'],positions=positions))
                continue
            if args.compare_contour:
                a,old,pos_a = measure(name,target,[model],raw=edge,mode=before_mode)
                b,new,pos_b = measure(name,target,[model],raw=True,mode=after_mode)
                candidates = b.pop('top', [])
                for item in candidates:
                    ref = refs[item['id']]
                    item.update(name=ref['name'],title=ref['title'],correct=item['id']==target)
                geometry.append(dict(file=name,control=True,unit=refs[target]['unit'],old=a,new=b))
                details.append(dict(file=name,target=target,raw=old,before=new,after=new,candidates=candidates,
                                    metal=b['hint'],positions=[pos_a,pos_b]))
                continue
            if args.compare_metal:
                (old, new), hint, positions = measure(name, target, [model, model])
                details.append(dict(file=name, target=target, raw=old, before=new, after=new, metal=hint, positions=positions))
                continue
            raw, = measure(name, target, [model], raw=True)
            ranks = measure(name, target, [model, candidate] if candidate else [model])
            details.append(dict(file=name, target=target, raw=raw, before=ranks[0], after=ranks[-1]))
        browser.close()
    scores, processing = {}, {}
    lines = [f'Обучение {len(train)} · контроль {len(test)} · повторы {duplicates}',
             'Все номиналы, без OCR. Правильный эталон среди первых вариантов.']
    lines.append('Металл и край · выключено → включено' if args.compare_metal else 'Подготовка фото · одна модель · архив → исправленный фон')
    if args.compare_contour:
        lines[-1] = ('Край 372 → 373' if edge else 'Контур 371 → 372') + f' · геометрия {len(geometry)} фото · точность только на контроле'
    if args.compare_joint:
        lines[-1] = 'Совместная оценка 372 → 373 → 374. Итоговые изменения относительно 372.'
    if args.compare_register:
        lines[-1] = 'Совмещение 374 → 375 · весь набор, точность только на контроле'
    if args.compare_ranks:
        lines[-1] = 'Ранжирование 375 → 376 · точность ниже только на контроле'
    if args.compare_wide:
        lines[-1] = 'Поиск 377 → 378 · контроль' if args.compare_multi else 'Поиск 8 → авто · контроль'
    n = len(test)
    for k in (1, 5):
        a, b = [sum(d['target'] in d[key][:k] for d in details) for key in ('raw', 'before')]
        processing[k] = dict(before=a, after=b, total=n)
        lines.append(f'Топ-{k}   {a}/{n} ({a/n:.1%}) → {b}/{n} ({b/n:.1%})   {(b-a)*100/n:+.1f} п.п.')
        if b < a:
            lines.append('Обработка ухудшила результат. Проверьте кадры перед обучением.')
    if args.compare_metal:
        def unit_hits(field):
            return sum(refs[d[field][0]]['unit'] == refs[d['target']]['unit'] for d in details)
        processing['unit'] = dict(before=unit_hits('raw'), after=unit_hits('before'), total=n)
        lines.append(f"Номинал первого ответа {unit_hits('raw')}/{n} → {unit_hits('before')}/{n}")
    if args.compare_joint:
        for k in (1,5):
            processing[k]['middle'] = sum(d['target'] in d['middle'][:k] for d in details)
        processing['unit']['middle'] = unit_hits('middle')
    if candidate:
        lines.append('Переобучение · исправленный фон · исходная модель → кандидат')
    for k in ((1, 5) if candidate else ()):
        a, b = [sum(d['target'] in d[key][:k] for d in details) for key in ('before', 'after')]
        n = len(test)
        scores[k] = dict(before=a, after=b, total=n)
        lines.append(f'Топ-{k}   до {a}/{n} ({a/n:.1%}) → после {b}/{n} ({b/n:.1%})   {(b-a)*100/n:+.1f} п.п.')
    if len(test) < 30 or len(set(i for _, i in test)) < 5:
        lines.append('Мало контрольных снимков или типов. Только пробный результат.')
    if not candidate:
        lines.append('Только проверка. Веса не создавались.')
    elif any(v['after'] < v['before'] for v in scores.values()):
        lines.append('Есть ухудшение. Оставьте прежние веса.')
    elif scores[1]['after'] == scores[1]['before']:
        lines.append('Роста точности первого ответа нет.')
    else:
        lines.append('Первый ответ улучшился на этой выборке. Проверьте на свежих фото.')
    report = dict(outside=outside,geometry=geometry, processing=processing, scores=scores, training=train, control=details, duplicates=duplicates,
                  baseline_sha256=digest(original), index_sha256=digest(index),
                  references={i: [r['country'], r['title']] for i, r in enumerate(refs)})
    out.mkdir(parents=True)
    (out / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), 'utf8')
    (out / 'report.txt').write_text('\n'.join(lines), 'utf-8-sig')
    if candidate:
        (out / 'baseline.js').write_bytes(original)
        (out / 'euro-network.js').write_text('// MOONeta 364\nwindow.euroWeights = ' + json.dumps(candidate) + ';\n', 'utf8')
    print(*lines, out, sep='\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compare-ranks', action='store_true')
    parser.add_argument('--reuse', type=Path)
    parser.add_argument('--compare-multi',action='store_true')
    parser.add_argument('--compare-wide',action='store_true')
    parser.add_argument('--compare-register', action='store_true')
    parser.add_argument('--compare-joint', action='store_true')
    parser.add_argument('--compare-edge', action='store_true')
    parser.add_argument('--compare-contour', action='store_true')
    parser.add_argument('--compare-metal', action='store_true', help='Сравнение без переобучения на контрольных фото')
    parser.add_argument('--catalog', action='store_true', help='Только синтетическая выборка шага 369')
    parser.add_argument('--check-only', action='store_true', help='Сравнить подготовку на всех фото без обучения')
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--index', type=Path, default=HERE.parent / 'media/euro-faces-v1.json')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--browser', help='Путь к установленному Chromium или Edge')
    try:
        args = parser.parse_args()
        if args.compare_multi:
            args.compare_wide = True
        if args.compare_wide:
            if args.compare_ranks or args.reuse:
                parser.error('Для расширенного поиска нужны новые измерения.')
            args.compare_register = True
        if args.compare_ranks:
            args.compare_register = True
        if args.compare_register and (not args.catalog or args.check_only or args.compare_metal or
                                      args.compare_joint or args.compare_edge or args.compare_contour):
            parser.error('Используйте --catalog --compare-register')
        if args.compare_joint:
            if args.compare_edge:
                parser.error('Выберите одно сравнение')
            args.compare_edge = True
        if args.compare_edge:
            if args.compare_contour:
                parser.error('Выберите одно сравнение')
            args.compare_contour = True
        if args.compare_contour and (not args.catalog or args.check_only or args.compare_metal):
            parser.error('Для сравнения контуров используйте --catalog --compare-contour')
        run(args)
    except (Error, BadZipFile, ValueError, KeyError, TypeError, OSError, RuntimeError) as exc:
        parser.error(str(exc))

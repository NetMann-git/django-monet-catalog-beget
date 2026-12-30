"""One background check per local Django development process."""
import json
import subprocess
import sys
import threading
from pathlib import Path
from tempfile import TemporaryDirectory

from django.conf import settings
from django.contrib import admin, messages
from . import euro_model_versions as versions
from . import euro_variants as variants
from . import euro_real as real
from . import euro_scale as scale, euro_scale_report as reports
from zipfile import ZipFile
from django.core.management import CommandError
from django.http import JsonResponse, HttpResponseForbidden, HttpResponse, Http404
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from . import euro_training_history as history
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .coin_sync_ui import checkpoint, sync, vault
from .euro_training_sync import download

_lock = threading.Lock()
_jobs = {}


def verify(archive, output, index, train=False, catalog=False, metal=False, contour=False, edge=False, joint=False, registration=False, ranking=False, reuse=None, wide=False, multi=False):
    result = subprocess.run(
        [sys.executable, '-X', 'utf8', str(settings.BASE_DIR / 'tools/retrain_euro_network.py'),
         '--archive', str(archive), '--index', str(index), '--output', str(output)] + (['--catalog','--compare-multi'] if multi else ['--catalog','--compare-wide'] if wide else ['--catalog','--compare-ranks'] + (['--reuse',str(reuse)] if reuse else []) if ranking else ['--catalog','--compare-register'] if registration else ['--catalog','--compare-joint'] if joint else ['--catalog','--compare-edge'] if edge else ['--catalog','--compare-contour'] if contour else ['--catalog','--compare-metal'] if metal else ['--catalog'] if catalog else [] if train else ['--check-only']),
        capture_output=True, encoding='utf8', errors='replace', timeout=7200, cwd=settings.BASE_DIR)
    if result.returncode:
        error = result.stderr
        if 'No module named' in error:
            raise CommandError('В окружении проекта установите зависимости обучения через python -m pip install numpy playwright.')
        if 'Executable doesn' in error or 'BrowserType.launch' in error:
            raise CommandError('Проверьте установку Chromium командой python -m playwright install chromium.')
        if 'error: ' in error:
            raise CommandError(error.split('error: ', 1)[1].splitlines()[0][:300])
        raise CommandError('Ошибка проверки. Проверьте зависимости шага 364 и индекс каталога.')
    report = json.loads((output / 'report.json').read_text('utf8'))
    metrics = report['scores' if train else 'processing']
    training = report.get('training', [])
    types = {r['target'] for r in report['control']}
    if train:
        learned = {pair[1] for pair in training}
        if len(learned) < 2 or not types or learned & types:
            raise CommandError('Проверьте разделение обучающих и контрольных эталонов.')
    rows = []
    for k in (('1', '5', 'unit') if metal or contour or registration else ('1', '5')):
        counts = metrics[k]
        total = counts['total']
        before, after = counts['before'], counts['after']
        rows.append(dict(k=k, before=f'{before}/{total} · {before/total:.1%}',
                         after=f'{after}/{total} · {after/total:.1%}',
                         delta=f'{(after-before)*100/total:+.1f} п.п.'))
        if joint:
            middle = counts['middle']
            rows[-1]['middle'] = f'{middle}/{total} · {middle/total:.1%}'
    verdict = ''
    if train:
        if any(m['after'] < m['before'] for m in metrics.values()):
            verdict = 'Есть ухудшение. Оставьте рабочую модель.'
        elif metrics['1']['after'] == metrics['1']['before']:
            verdict = 'Точность первого ответа не выросла.'
        else:
            verdict = 'Первый ответ улучшился на этой выборке. Проверьте на новых снимках.'
    return dict(rows=rows, types=len(types), repeats=report['duplicates'], small=total < 30 or len(types) < 5,
                trained=train, train_count=len(training), train_types=len(learned) if train else 0,
                control_count=total, verdict=verdict)


def worker(uid, name, username, train=False):
    def progress(text):
        _jobs[uid] = dict(running=True, message=text)

    try:
        index = Path(settings.MEDIA_ROOT) / 'euro-faces-v1.json'
        if not index.is_file():
            raise CommandError('Нет локального индекса. Выполните python manage.py build_euro_index --settings=config.settings.dev')
        key = vault.credential(name)
        if not key:
            raise CommandError('Сохраните ключ Beget в Windows через синхронизацию «Моей коллекции».')
        with TemporaryDirectory(prefix='mooneta365-') as tmp:
            archive = Path(tmp) / 'approved.zip'
            count = download(sync.remote, key, username, archive, progress)
            if train and count < 3:
                raise CommandError(f'Загружено фото — {count}. Для переобучения нужны минимум два разных '
                                   'учебных эталона и один контрольный. Добавьте фото других типов монет.')
            progress(f'Получено фото — {count}. ' + ('Обучаем модель и сравниваем ответы на контрольных снимках…'
                                                      if train else 'Проверяем точность в локальном Chromium…'))
            result = verify(archive, Path(tmp) / 'report', index, train)
            history.save(uid, archive, Path(tmp) / 'report', index, dict(count=count, **result))
        _jobs[uid] = {}
    except CommandError as exc:
        _jobs[uid] = dict(error=str(exc))
    except subprocess.TimeoutExpired:
        _jobs[uid] = dict(error='Проверка превысила два часа.')
    except Exception:
        _jobs[uid] = dict(error='Не удалось завершить проверку. Проверьте доступ к временной папке и версии кода на ПК и Beget.')
    finally:
        _lock.release()


def catalog_worker(uid, action, amount, limit, token):
    def progress(text):
        _jobs[uid] = dict(running=True, message=text)
    try:
        index = Path(settings.MEDIA_ROOT) / 'euro-faces-v1.json'
        if not index.is_file():
            raise CommandError('Пересоберите локальный индекс командой build_euro_index.')
        if action == 'generate':
            variants.create(uid, index, int(amount), int(limit), progress)
        else:
            archive = variants.dataset(uid)
            with ZipFile(archive) as z:
                meta = json.loads(z.read('catalog.json'))
            if meta['token'] != token or meta['index'] != variants.checksum(index.read_bytes()):
                raise CommandError('Набор или индекс изменился. Проверьте набор и повторите запуск.')
            if not meta['ready']:
                raise CommandError('Недостаточно разных эталонов для обучения и контроля.')
            ranking = action == 'catalog_ranks'
            multi = action == 'catalog_multi'
            wide = multi or action == 'catalog_wide'
            registration = wide or ranking or action == 'catalog_register'
            reuse = None
            if ranking:
                for path in sorted(history.directory(uid).glob('*.zip'),reverse=True):
                    if path.is_symlink() or not history.RUN.fullmatch(path.stem):
                        continue
                    try:
                        with ZipFile(path) as previous:
                            saved = json.loads(previous.read('summary'))
                        if saved.get('registration') and not saved.get('wide') and not saved.get('ranking') and saved.get('index')==meta['index']:
                            reuse = path
                            break
                    except versions.FILE_ERRORS:
                        continue
            joint = action == 'catalog_joint'
            edge = joint or action == 'catalog_edge'
            contour = edge or action == 'catalog_contour'
            metal = action == 'catalog_metal'
            progress("Поиск 377 и 378, затем проверка по эталону…" if multi else "Сравниваем 8, 16, 32 и 64 кандидата на всех снимках…" if wide else "Сравниваем четыре формулы ранжирования…" if ranking else "Совмещаем снимки с эталонами и сравниваем 374 и 375…" if registration else "Сравниваем версии 372, 373 и 374…" if joint else "Сравниваем форму края 372 и 373…" if edge else "Сравниваем контуры на всём наборе и ответы на контроле…" if contour else "Сравниваем с анализом металла и без него…" if metal else f"Обучаем на вариантах каталога. Снимков — {meta['count']}.")
            with TemporaryDirectory(prefix='mooneta369-') as tmp:
                output = Path(tmp) / 'report'
                result = verify(archive, output, index, not (metal or contour or registration), True, metal, contour, edge, joint, registration, ranking, reuse, wide, multi)
                history.save(uid, archive, output, index, dict(count=meta['count'], synthetic=True, multi=multi, wide=wide, ranking=ranking, registration=registration, joint=joint, edge=edge, contour=contour, metal=metal, **result))
        _jobs[uid] = {}
    except CommandError as exc:
        _jobs[uid] = dict(error=str(exc))
    except ImportError:
        _jobs[uid] = dict(error='Установите NumPy на ПК.')
    except subprocess.TimeoutExpired:
        _jobs[uid] = dict(error='Обучение превысило два часа. Создайте меньший набор.')
    except Exception:
        _jobs[uid] = dict(error='Проверьте параметры, локальные фото, индекс и свободное место.')
    finally:
        _lock.release()


def scale_worker(uid,key):
    def progress(done,total,eta):
        _jobs[uid] = dict(running=True,scale=key,eta=f'{eta//60} мин {eta%60} с')
    try:
        runner = real.run if reports.summary(uid,key).get('real') else scale.run
        runner(uid,key,progress)
    finally:
        _jobs[uid] = {}
        _lock.release()


def scale_action(request,uid,action):
    key = request.POST.get('scale','')
    if action=='scale_pause':
        scale.pause(uid,key)
    elif action in ('scale_real','scale_direct','scale_start','scale_resume','scale_compare','scale_known','scale_network','scale_geometry'):
        if not _lock.acquire(False):
            if action=='scale_real':
                return JsonResponse(dict(error='Дождитесь остановки текущей операции.'),status=400)
            messages.error(request,'Дождитесь остановки текущей операции.')
            return redirect(request.path)
        launched = False
        try:
            if action=='scale_real':
                key = real.create(uid,request)
            elif action=='scale_direct':
                key = scale.direct_start(uid)
            elif action=='scale_start':
                key = scale.start(uid,scale.options(request.POST))
            elif action=='scale_geometry':
                key = scale.geometry_start(uid,key)
            elif action=='scale_network':
                key = scale.network_start(uid,key)
            elif action=='scale_known':
                key = scale.compare_start(uid,key,known=True)
            elif action=='scale_compare':
                key = scale.compare_start(uid,key)
            else:
                scale.pause(uid,key,False)
            _jobs[uid] = dict(running=True,scale=key)
            threading.Thread(target=scale_worker,args=(uid,key),daemon=True).start()
            launched = True
        except (CommandError, OSError, RuntimeError, scale.sqlite3.Error) as exc:
            if action=='scale_real':
                return JsonResponse(dict(error=str(exc)),status=400)
            messages.error(request,str(exc))
            return redirect(request.path)
        finally:
            if not launched:
                _jobs[uid] = {}
                _lock.release()
    else:
        return HttpResponseForbidden()
    return redirect(request.path+'?scale='+key)


@never_cache
@require_http_methods(['GET', 'POST'])
def panel(request):
    state = checkpoint(request)
    if not request.user.is_superuser or not state:
        return HttpResponseForbidden('Нужны локальный суперпользователь и настроенная синхронизация коллекции.')
    uid = request.user.pk
    if request.method=='POST' and 'wifi' in request.POST:
        from .coin_wifi import control
        return control(request)
    if request.method=='POST' and request.POST.get('action','').startswith('scale_'):
        return scale_action(request,uid,request.POST['action'])
    if request.method=='GET' and 'real' in request.GET:
        try:
            context = dict(admin.site.each_context(request),title='Реальные фотографии · 394',**real.choices())
        except (CommandError,OSError) as exc:
            messages.error(request,str(exc))
            return redirect(request.path)
        return TemplateResponse(request,'admin/euro_real.html',context)
    if request.method=='GET' and 'scale' in request.GET:
        key = request.GET['scale']
        if 'asset' in request.GET:
            return scale.image(uid,key,request.GET['asset'],request.GET.get('num',''))
        state = _jobs.get(uid,{})
        active = state.get('scale')==key
        context = dict(admin.site.each_context(request),title='Проверка распознавания · 378',
                       active=active,eta=state.get('eta'),busy=_lock.locked())
        context.update(reports.report(uid,key,request.GET))
        if context['scale_job'].get('real'):
            context['title']='Реальные фотографии · 394'
        return TemplateResponse(request,'admin/euro_scale.html',context)
    if request.method == 'GET' and 'variant' in request.GET:
        try:
            number = int(request.GET['variant'])
            with ZipFile(variants.dataset(uid)) as z:
                if not 1 <= number <= 12:
                    raise Http404
                return HttpResponse(z.read(f'photos/{number}.jpg'), content_type='image/jpeg')
        except versions.FILE_ERRORS:
            raise Http404
    if request.method == 'GET' and 'image' in request.GET:
        return history.image(uid, request.GET.get('run', ''), request.GET['image'], request.GET.get('prepared') == '1')
    if request.method == 'POST':
        action = request.POST.get('action')
        if action in ('generate', 'catalog_train', 'catalog_metal', 'catalog_contour', 'catalog_edge', 'catalog_joint', 'catalog_register', 'catalog_ranks', 'catalog_wide', 'catalog_multi'):
            if _lock.acquire(False):
                _jobs[uid] = dict(running=True, message='Подготовка локальных фотографий…')
                try:
                    args = (uid, action, request.POST.get('amount'), request.POST.get('limit'), request.POST.get('token'))
                    threading.Thread(target=catalog_worker, args=args, daemon=True).start()
                except RuntimeError:
                    _jobs[uid] = dict(error='Не удалось запустить фоновую задачу.')
                    _lock.release()
            return redirect(request.path)
        if request.POST.get('action') in ('apply_model', 'rollback_model'):
            run = request.POST.get('run', '')
            if not _lock.acquire(False):
                messages.error(request, 'Дождитесь завершения текущей операции.')
            else:
                try:
                    messages.success(request, versions.change(uid, request.POST))
                except CommandError as exc:
                    messages.error(request, str(exc))
                except versions.FILE_ERRORS:
                    messages.error(request, 'Проверьте модель, архив, резервную копию и права записи на ПК.')
                finally:
                    _lock.release()
            return redirect(request.path + ('?run=' + run if history.RUN.fullmatch(run) else ''))
        if request.POST.get('action') == 'delete':
            if request.POST.get('confirmed') != 'yes':
                return HttpResponseForbidden()
            history.selected_file(uid, request.POST.get('run', '')).unlink()
            return redirect(request.path)
        users = state['users']
        name = vault.target(request.user, users)
        train = request.POST.get('action') == 'train'
        thread = threading.Thread(target=worker, args=(uid, name, users['server'], train), daemon=True)
        if _lock.acquire(False):
            _jobs[uid] = dict(running=True, message='Запрашиваем одобренные фотографии с Beget…')
            try:
                thread.start()
            except RuntimeError:
                _jobs[uid] = dict(error='Не удалось запустить фоновую проверку.')
                _lock.release()
        return redirect(request.path)
    context = dict(admin.site.each_context(request), title='Обучение нейросети',
                   job=_jobs.get(uid, {}), busy=_lock.locked())
    context['error'] = context['job'].get('error')
    if not context['busy']:
        try:
            context.update(scale_history=reports.listing(uid),scale_units=scale.UNITS,
                           scale_kinds=scale.KINDS,scale_amounts=scale.AMOUNTS,scale_limits=scale.LIMITS)
            context.update(history.gallery(uid, request.GET))
            context['versions'] = versions.status(uid, context.get('job') or {})
            dataset = variants.dataset(uid)
            if dataset.exists():
                with ZipFile(dataset) as z:
                    meta = json.loads(z.read('catalog.json'))
                context.update(catalog=meta, previews=range(1,meta['variants']+1))
        except versions.FILE_ERRORS:
            context['error'] = 'Не удалось прочитать локальные версии моделей.'
        except CommandError as exc:
            context['error'] = str(exc)
    return TemplateResponse(request, 'admin/euro_training_check.html', context)

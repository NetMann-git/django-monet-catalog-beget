"""One background check per local Django development process."""
import json
import subprocess
import sys
import threading
from pathlib import Path
from tempfile import TemporaryDirectory

from django.conf import settings
from django.contrib import admin
from django.core.management import CommandError
from django.http import HttpResponseForbidden
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from . import euro_training_history as history
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .coin_sync_ui import checkpoint, sync, vault
from .euro_training_sync import download

_lock = threading.Lock()
_jobs = {}


def verify(archive, output, index):
    result = subprocess.run(
        [sys.executable, '-X', 'utf8', str(settings.BASE_DIR / 'tools/retrain_euro_network.py'),
         '--archive', str(archive), '--index', str(index), '--output', str(output), '--check-only'],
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
    rows = []
    for k in ('1', '5'):
        counts = report['processing'][k]
        total = counts['total']
        before, after = counts['before'], counts['after']
        rows.append(dict(k=k, before=f'{before}/{total} · {before/total:.1%}',
                         after=f'{after}/{total} · {after/total:.1%}',
                         delta=f'{(after-before)*100/total:+.1f} п.п.'))
    types = len({r['target'] for r in report['control']})
    return dict(rows=rows, types=types, repeats=report['duplicates'], small=total < 30 or types < 5)


def worker(uid, name, username):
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
            progress(f'Получено фото — {count}. Сравниваем результаты в локальном Chromium…')
            result = verify(archive, Path(tmp) / 'report', index)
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


@never_cache
@require_http_methods(['GET', 'POST'])
def panel(request):
    state = checkpoint(request)
    if not request.user.is_superuser or not state:
        return HttpResponseForbidden('Нужны локальный суперпользователь и настроенная синхронизация коллекции.')
    uid = request.user.pk
    if request.method == 'GET' and 'image' in request.GET:
        return history.image(uid, request.GET.get('run', ''), request.GET['image'])
    if request.method == 'POST':
        if request.POST.get('action') == 'delete':
            if request.POST.get('confirmed') != 'yes':
                return HttpResponseForbidden()
            history.selected_file(uid, request.POST.get('run', '')).unlink()
            return redirect(request.path)
        users = state['users']
        name = vault.target(request.user, users)
        thread = threading.Thread(target=worker, args=(uid, name, users['server']), daemon=True)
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
            context.update(history.gallery(uid, request.GET))
        except CommandError as exc:
            context['error'] = str(exc)
    return TemplateResponse(request, 'admin/euro_training_check.html', context)

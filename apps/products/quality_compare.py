"""Read-only comparison. Only public catalogue models are included."""
import hashlib
import json
import logging
from collections import defaultdict
from decimal import Decimal
from urllib.parse import unquote

from django.conf import settings
from django.core.files.storage import default_storage
from django.core.management.base import CommandError
from django.db.models import Max
from django.http import StreamingHttpResponse

from .coin_photos import coin_photos, media_photo_path
from .models import Continent, Country, Period, CurrencySystem, Denomination, CoinType, CoinIssue
from .quality_corrections import corrections

SECTIONS = {
    'continent': ('Континенты', Continent, '', 500),
    'country': ('Страны', Country, 'continent', 800),
    'period': ('Периоды', Period, 'country', 800),
    'currency': ('Денежные системы', CurrencySystem, 'period__country', 800),
    'value': ('Номиналы', Denomination, 'currency_system__period__country', 1200),
    'type': ('Типы', CoinType, 'denomination__currency_system__period__country', 350),
    'issue': ('Выпуски', CoinIssue, 'coin_type__denomination__currency_system__period__country', 1500),
    'photo': ('Фотографии', CoinType, 'denomination__currency_system__period__country', 180),
    'fix': ('Исправления', None, '', 1),
}


def identity(obj):
    if isinstance(obj, (Continent, Country)):
        return [obj.slug]
    if isinstance(obj, CoinIssue):
        return identity(obj.coin_type) + [obj.year, obj.mint, obj.variety]
    if isinstance(obj, CoinType):
        return identity(obj.denomination) + [obj.catalog_number]
    parent = {Denomination: 'currency_system', CurrencySystem: 'period', Period: 'country'}
    return identity(getattr(obj, parent[type(obj)])) + [obj.slug]


def fields(obj):
    result = {}
    for field in obj._meta.fields:
        if field.primary_key or field.is_relation:
            continue
        value = field.value_from_object(obj)
        if isinstance(value, Decimal):
            value = format(value.normalize(), 'f')
        if hasattr(value, 'name'):
            value = value.name or ''
        result[field.name] = value
    if isinstance(obj, Country):
        result['continent'] = obj.continent.slug if obj.continent_id else None
    return result


def photos(t):
    paths = {}
    if isinstance(t.catalog_photos, dict):
        for side, item in t.catalog_photos.items():
            path = item.get('path') if isinstance(item, dict) else None
            paths[side] = media_photo_path(path) if isinstance(path, str) else ''
    for side in ('obverse', 'reverse', 'edge'):
        image = getattr(t, side + '_image')
        if image:
            paths['upload_' + side] = image.name
    period = t.denomination.currency_system.period
    if period.country.slug == 'austria' and period.slug == 'ucoin-311':
        for item in coin_photos(t, period):
            side = item['side']
            if side not in paths and 'upload_' + side not in paths:
                paths[side] = unquote(item['url'].removeprefix(settings.MEDIA_URL))
    for side, path in paths.items():
        digest = hashlib.sha256()
        try:
            if not path:
                raise FileNotFoundError
            with default_storage.open(path, 'rb') as stream:
                for block in iter(lambda: stream.read(262144), b''):
                    digest.update(block)
            checksum = digest.hexdigest()
        except FileNotFoundError:
            checksum = None
        yield [identity(t) + [side], {'path': path, 'sha256': checksum}]


def page(section, cursor):
    if section not in SECTIONS or type(cursor) is not int or not 0 <= cursor < 2**63:
        raise CommandError('Неверные параметры сверки.')
    _, model, related, size = SECTIONS[section]
    if model is None:
        rows = []
        for g in corrections():
            for item in g['problems']:
                item.pop('pk', None)
                item.pop('ids', None)
            g['problems'].sort(key=lambda i: i['label'])
            rows.append([[str(g['step'])], g])
        return dict(rows=rows, end=True, cursor=0, total=len(rows), maximum=0, count=len(rows))
    query = model.objects.order_by('pk')
    total = query.count()
    maximum = query.aggregate(m=Max('pk'))['m'] or 0
    if related:
        query = query.select_related(related)
    items = list(query.filter(pk__gt=cursor)[:size])
    rows = ([r for obj in items for r in photos(obj)] if section == 'photo'
            else [[identity(obj), fields(obj)] for obj in items])
    last = items[-1].pk if items else cursor
    return dict(rows=rows, end=last >= maximum, cursor=last, total=total,
                maximum=maximum, count=len(items))


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def differences(a, b, section):
    for k in sorted(a.keys() | b.keys(), key=encode):
        x, y = sorted(a.get(k, []), key=encode), sorted(b.get(k, []), key=encode)
        if x == y:
            if section == 'photo' and any(not r['sha256'] for r in x):
                yield [k, 'Нет файла с обеих сторон', x, y]
            elif section == 'fix' and any(r['ok'] != r['total'] for r in x):
                yield [k, 'Обе стороны требуют проверки', x, y]
            continue
        if not x or not y:
            yield [k, 'Только ПК' if x else 'Только Beget', x, y]
        elif len(x) != 1 or len(y) != 1:
            yield [k, 'Состав группы', x, y]
        else:
            for field in sorted(x[0].keys() | y[0].keys()):
                if field not in x[0] or field not in y[0] or x[0][field] != y[0][field]:
                    yield [k, field, x[0].get(field), y[0].get(field)]


def events(fetch):
    for section, (title, *_) in SECTIONS.items():
        sides = []
        for label, read in [('ПК', page), ('Beget', fetch)]:
            data = defaultdict(list)
            cursor = count = 0
            stamp = None
            while True:
                batch = read(section, cursor)
                current = (batch['total'], batch['maximum'])
                count += batch['count']
                if (stamp is not None and stamp != current or count > current[0]
                        or not batch['end'] and batch['cursor'] <= cursor
                        or batch['end'] and count != current[0]):
                    raise CommandError('Состав каталога изменился. Повторите сверку.')
                stamp = current
                for key, row in batch['rows']:
                    data[tuple(key)].append(row)
                yield dict(progress=f'{title} · {label} · {count} / {current[0]}'
                      + (' типов' if section == 'photo' else ''))
                cursor = batch['cursor']
                if batch['end']:
                    break
            sides.append(data)
        yield dict(title=title, counts=[sum(map(len, d.values())) for d in sides],
                   rows=list(differences(*sides, section)))
    yield dict(done=True)


def compare(request):
    from .coin_sync_ui import checkpoint, vault, sync

    def stream():
        try:
            state = checkpoint(request)
            if not state:
                raise CommandError('Откройте центр под владельцем локальной синхронизации.')
            users = state['users']
            key = vault.credential(vault.target(request.user, users))
            if not key:
                raise CommandError('Сохраните ключ Beget в настройках синхронизации.')

            def fetch(section, cursor):
                return sync.remote(key, action='quality465', username=users['server'],
                                   section=section, cursor=cursor)['batch']

            for event in events(fetch):
                yield encode(event) + '\n'
        except CommandError as exc:
            yield encode(dict(error=str(exc))) + '\n'
        except Exception:
            logging.getLogger(__name__).exception('Сверка каталогов')
            yield encode(dict(error='Проверка прервана. Проверьте журнал Django.')) + '\n'

    response = StreamingHttpResponse(stream(), content_type='application/x-ndjson')
    response['Cache-Control'] = 'no-store'
    return response

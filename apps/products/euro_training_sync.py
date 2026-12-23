"""Read-only, authenticated transfer of approved euro training examples."""
import base64
import hashlib
import json
from zipfile import ZipFile

from .coin_backup import require
from .euro_training import CONSENT
from .models import EuroTrainingPhoto

PAGE = 6


def api(user, data):
    require(user.is_superuser and user.is_staff and user.get_username() == data['username'],
            'Нужен ключ администратора Beget, привязанный к этой синхронизации.')
    rows = EuroTrainingPhoto.objects.filter(approved=True, consent=CONSENT).order_by('pk')
    if data['action'] == 'training_index':
        return dict(entries=list(rows.values_list('pk', 'fingerprint', 'coin_id')))
    ids = data['ids']
    require(isinstance(ids, list) and 0 < len(ids) <= PAGE and
            all(type(i) is int and i > 0 for i in ids), 'Ошибка списка фотографий.')
    records = []
    for photo in rows.filter(pk__in=ids).select_related('coin__denomination__currency_system__period__country'):
        coin = photo.coin
        records.append(dict(id=photo.pk, coin_type=coin.pk, country=coin.denomination.currency_system.period.country.slug,
                            denomination=coin.denomination.name, title=coin.title, category=coin.category,
                            consent=photo.consent, jpeg=base64.b64encode(photo.jpeg).decode('ascii')))
    return dict(records=records)


def download(remote, key, username, dest, progress):
    def manifest():
        return remote(key, action='training_index', username=username)['entries']

    entries = manifest()
    require(entries, 'Пока нет одобренных фотографий на Beget.')
    require(len(entries) <= 20000, 'Слишком большая выгрузка для одной проверки.')
    labels = []
    changed = 'Список одобренных фото изменился. Запустите проверку ещё раз.'
    with ZipFile(dest, 'x') as out:
        for start in range(0, len(entries), PAGE):
            batch = entries[start:start + PAGE]
            records = remote(key, action='training_batch', username=username, ids=[r[0] for r in batch])['records']
            require(len(records) == len(batch), changed)
            for record, (pk, fingerprint, coin) in zip(records, batch):
                require(type(pk) is int and record['id'] == pk and record['coin_type'] == coin
                        and record['consent'] == CONSENT, changed)
                blob = base64.b64decode(record.pop('jpeg'), validate=True)
                require(len(blob) <= 2_000_000 and hashlib.sha256(blob).hexdigest() == fingerprint,
                        'Не совпадает контрольная сумма фото. Проверьте выгрузку.')
                record['file'] = f'photos/{pk}.jpg'
                out.writestr(record['file'], blob)
                labels.append(record)
            progress(f'Получено с Beget {len(labels)} из {len(entries)}')
        require(entries == manifest(), changed)
        out.writestr('labels.json', json.dumps(labels, ensure_ascii=False))
    return len(labels)

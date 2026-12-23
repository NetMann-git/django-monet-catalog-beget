import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from django.contrib.auth import get_user_model
from django.core.management import CommandError
from django.test import TestCase, Client
from django.urls import reverse

from apps.products.coin_sync_api import token_hash
from apps.products.euro_training import CONSENT
from apps.products.euro_training_sync import download
from apps.products.models import Country, Period, CurrencySystem, Denomination, CoinType, EuroTrainingPhoto


class PanelTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        cfg = self.settings(MOONETA_SYNC_HOME=str(self.root), MOONETA_SYNC_CLIENT_DIR=self.root,
                            ALLOWED_HOSTS=['localhost', 'testserver'])
        cfg.enable()
        self.addCleanup(cfg.disable)
        self.user = get_user_model().objects.create_superuser(username='admin', password='testing')
        self.key = 'a' * 64
        (self.root / 'device.json').write_text(json.dumps(dict(user=self.user.pk, username='admin',
                                                               hash=token_hash(self.key))))
        (self.root / 'baseline.json').write_text(json.dumps(dict(users=dict(local='admin', server='admin'))))
        self.client.force_login(self.user)
        self.url = reverse('admin:euro_training_check')
        self.api = reverse('collection_sync_api')
        self.local = dict(HTTP_HOST='localhost')
        country = Country.objects.create(name='Испания', slug='spain')
        period = Period.objects.create(country=country, name='Евро', slug='euro')
        system = CurrencySystem.objects.create(period=period, name='Евро', slug='euro')
        d = Denomination.objects.create(currency_system=system, name='1 евро', slug='1-euro')
        self.coin = CoinType.objects.create(title='Портрет', denomination=d, category='1')

    def add(self, i, approved=True, consent=CONSENT):
        data = str(i).encode()
        return EuroTrainingPhoto.objects.create(coin=self.coin, approved=approved, consent=consent,
                                               jpeg=data, fingerprint=hashlib.sha256(data).hexdigest())

    def remote(self, key, **data):
        response = self.client.post(self.api, data, content_type='application/json', secure=True,
                                    HTTP_X_MOONETA_KEY=key)
        if response.status_code != 200:
            raise CommandError(response.json()['error'])
        return response.json()

    def test_api(self):
        for i in range(7):
            self.add(i)
        self.add(7, False)
        self.add(8, consent='old')
        dest = self.root / 'training.zip'
        self.assertEqual(download(self.remote, self.key, 'admin', dest, lambda txt: None), 7)
        with ZipFile(dest) as z:
            self.assertEqual(len(json.loads(z.read('labels.json'))), 7)
            self.assertEqual(len(z.namelist()), 8)

    def test_revocation(self):
        photo = self.add(1)
        def revoke(txt):
            photo.approved = False
            photo.save()
        with self.assertRaisesRegex(CommandError, 'изменился'):
            download(self.remote, self.key, 'admin', self.root / 'private.zip', revoke)

    def test_denied(self):
        for key, username in [('b'*64, 'admin'), (self.key, 'owner')]:
            with self.assertRaises(CommandError):
                self.remote(key, username=username, action='training_index')
        self.user.is_superuser = False
        self.user.save()
        with self.assertRaises(CommandError):
            self.remote(self.key, username='admin', action='training_index')
        self.assertEqual(self.client.get(self.url, **self.local).status_code, 403)

    def test_empty(self):
        with self.assertRaisesRegex(CommandError, 'нет одобренных'):
            download(self.remote, self.key, 'admin', self.root / 'private.zip', print)

    def test_panel(self):
        self.assertContains(self.client.get(reverse('admin:index'), **self.local), 'Обучение нейросети')
        self.assertContains(self.client.get(self.url, **self.local), 'Получить фото')
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.get(self.url, REMOTE_ADDR='192.0.2.1', **self.local).status_code, 403)
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(self.user)
        self.assertEqual(csrf.post(self.url, **self.local).status_code, 403)

    def test_click(self):
        from apps.products import euro_training_panel as panel
        with patch.object(panel, '_jobs', {}), patch.object(panel, '_lock') as lock, patch.object(panel.threading, 'Thread') as thread:
            lock.acquire.side_effect = [True, False]
            for _ in range(2):
                self.assertEqual(self.client.post(self.url, **self.local).status_code, 302)
            thread.return_value.start.assert_called_once()
            self.assertContains(self.client.get(self.url, **self.local), 'Запрашиваем')

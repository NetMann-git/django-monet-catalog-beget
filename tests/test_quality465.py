import json
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
from django.test import override_settings
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.core.management.base import CommandError
import test_catalog_quality as base
from apps.products import quality_compare as q, coin_sync_ui as ui


class Compare(base.Center):
    def test_compare(self):
        def read(key, action, username, section, cursor):
            self.assertEqual((action, username), ('quality465', 'server'))
            batch = q.page(section, cursor)
            if section == 'issue':
                batch['rows'][0][1]['title'] = 'другой'
            return json.loads(json.dumps(dict(batch=batch)))

        with patch.object(ui, 'checkpoint', return_value={'users': {'server': 'server'}}), \
                patch.object(ui.vault, 'target', return_value='device'), \
                patch.object(ui.vault, 'credential', return_value='secret'), \
                patch.object(ui.sync, 'remote', side_effect=read):
            response = self.client.post(self.url, {'action':'compare465'})
            with CaptureQueriesContext(connection) as queries:
                result = [json.loads(chunk) for chunk in response.streaming_content]
        self.assertTrue(result[-1]['done'])
        self.assertEqual([x['sql'][:100] for x in queries if not x['sql'].startswith(('SELECT', 'SAVEPOINT ', 'RELEASE SAVEPOINT '))], [])
        self.assertEqual(next(x for x in result if x.get('title')=='Выпуски')['rows'][0][1:], ['title','1','другой'])
        self.assertNotIn('secret', str(result))

    def test_files(self):
        with TemporaryDirectory() as folder, override_settings(MEDIA_ROOT=folder):
            self.coin.catalog_photos={'obverse':{'path':'a.jpg'}}
            self.coin.save()
            def checksum():
                return q.page('photo',0)['rows'][0][1]['sha256']
            self.assertIsNone(checksum())
            path=Path(folder)/'a.jpg'
            path.write_bytes(b'1')
            first=checksum()
            path.write_bytes(b'2')
            self.assertNotEqual(first,checksum())

    def test_guard(self):
        with self.assertRaises(CommandError):
            q.page('users',0)
        with self.assertRaises(CommandError):
            q.page('photo',-1)
        with patch.object(ui, 'checkpoint', return_value=None):
            r=self.client.post(self.url,{'action':'compare465'})
            self.assertIn('error', json.loads(next(iter(r.streaming_content))))

    def test_groups(self):
        a,b={'year':1990},{'year':1991}
        k=('coin',)
        self.assertFalse(list(q.differences({k:[a,b]},{k:[b,a]},'issue')))
        self.assertEqual(len(list(q.differences({k:[a,b]},{k:[a]},'issue'))),1)

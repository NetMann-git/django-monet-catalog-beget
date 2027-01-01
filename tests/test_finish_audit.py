from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.management import call_command, CommandError
from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext

from apps.products.finish_audit import analyse
from apps.products.models import Country, Period, CurrencySystem, Denomination, CoinType, CoinIssue, CoinSpecimen


def row(label, **kw):
    return dict(dict(type_id=1, year=2020, mint='А', country='Б', country_slug='b',
                     currency='abc', type_title='Монета', variety=label), **kw)


class FinishTests(SimpleTestCase):
    def group(self, *rows):
        return analyse(rows)['groups'][0]

    def test_quality(self):
        g = self.group(row('UNC', mintage_unc=0), row('BU', mintage_bu_unknown=True),
                       row('Proof', mintage_proof=1000))
        self.assertEqual(g['state'], 'candidate')
        self.assertEqual(g['preview'], ['0','+','1 000'])

    def test_keep(self):
        for other in (row('BU', mintage_bu=2, edge='Гладкий'),
                      row('BU', mintage_unc=9), row('F в звезде', mintage_bu=2),
                      row('', mintage_unc_unknown=True), row('')):
            g = self.group(row('', mintage_unc=9, edge='Надпись'), other)
            self.assertFalse(g['preview'])

    def test_scope(self):
        a = analyse([row('', mintage_unc=9), row('Proof', year=2019), row('BU', mint='Б'),
                     row('', type_id=2), row('', type_id=None)])
        self.assertEqual((len(a['groups']),a['single'],a['orphan']),(0,4,1))

    def test_luxembourg(self):
        g = self.group(row('Proof', mintage_proof=1000),
                       row('Позиция 1 в таблице тиражей', mintage_bu=5000),
                       row('Позиция 3 в таблице тиражей', mintage_unc=50000))
        self.assertEqual(g['state'], 'review')
        self.assertEqual(g['preview'], ['50 000','5 000','1 000'])


class DatabaseAudit(TestCase):
    def test_read_only(self):
        c = Country.objects.create(slug='test', name='Test')
        p = Period.objects.create(country=c, name='test', slug='test')
        s = CurrencySystem.objects.create(period=p, name='test', slug='test')
        d = Denomination.objects.create(currency_system=s, name='test', slug='one')
        t = CoinType.objects.create(denomination=d, title='<script>bad()</script>', category='1')
        i = CoinIssue.objects.create(coin_type=t, year=2020, mint='A', mintage_unc=50000)
        CoinIssue.objects.create(coin_type=t, year=2020, mint='A', variety='Proof', mintage_proof=1000)
        CoinSpecimen.objects.create(issue=i, notes='secret')
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'audit.html'
            with CaptureQueriesContext(connection) as ctx:
                call_command('audit_coin_finishes', output=path, stdout=StringIO())
            self.assertTrue(ctx and all(q['sql'].lstrip().upper().startswith('SELECT') for q in ctx))
            html = path.read_text(encoding='utf-8')
            self.assertIn('ID '+str(i.pk), html)
            self.assertIn('экз. 1', html)
            self.assertNotIn('secret', html)
            self.assertNotIn('<script>bad()', html)
            with self.assertRaises(CommandError):
                call_command('audit_coin_finishes', output=path, stdout=StringIO())

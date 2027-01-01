import json
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.management import call_command, CommandError
from django.test import TestCase

from apps.products.models import (Country, Period, CurrencySystem, Denomination, CoinType,
                                  CoinIssue, CoinIssueWish, CoinSpecimen)
from apps.products.varieties447 import PLAN, guard_import
from apps.products.plan449 import current_label


class Varieties447Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for r in PLAN:
            country, period, currency, denomination, number = r['key']
            c, _ = Country.objects.get_or_create(slug=country, name=country)
            p, _ = Period.objects.get_or_create(country=c, slug=period, name=period)
            s, _ = CurrencySystem.objects.get_or_create(period=p, slug=currency, name=currency)
            d, _ = Denomination.objects.get_or_create(currency_system=s, slug=denomination, name=denomination)
            t, _ = CoinType.objects.get_or_create(denomination=d, catalog_number=number, title=number, category='1')
            CoinIssue.objects.create(coin_type=t, year=r['year'], mint=r['mint'], title=number,
                                     variety=r['old'], mintage_note=r['note'], **r['amounts'])

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.backup = Path(tmp.name) / 'before.json'

    def run_fix(self, *args):
        buf = StringIO()
        call_command('fix_varieties447', *args, stdout=buf)
        return buf.getvalue()

    def test_round_trip(self):
        user = get_user_model().objects.create_user(username='owner')
        for issue in CoinIssue.objects.all():
            CoinSpecimen.objects.create(owner=user, issue=issue, notes='Keep')
            CoinIssueWish.objects.create(owner=user, issue=issue)

        def state():
            return [list(model.objects.order_by('pk').values()) for model in
                    (CoinIssue, CoinSpecimen, CoinIssueWish)]

        before = state()
        self.assertIn('К изменению 41.', self.run_fix())
        self.assertEqual(before, state())
        self.run_fix('--apply', '--backup', str(self.backup))
        after = state()
        self.assertEqual(before[1:], after[1:])
        self.assertEqual(len(after[0]), 41)
        for old, new, row in zip(before[0], after[0], PLAN):
            self.assertEqual(new, dict(old, variety=row['new'], mintage_note=''))
        self.assertIn('К изменению 0.', self.run_fix('--apply'))
        self.run_fix('--restore', str(self.backup), '--apply', '--backup', str(self.backup.with_suffix('.bak')))
        self.assertEqual(state(), before)

    def test_duplicate(self):
        issue = CoinIssue.objects.order_by('pk').last()
        issue.pk = None
        issue.variety = PLAN[-1]['new']
        issue.save()
        with self.assertRaises(CommandError):
            self.run_fix('--apply', '--backup', str(self.backup))
        self.assertFalse(self.backup.exists())

    def test_drift_and_existing_backup(self):
        self.backup.write_text('keep')
        with self.assertRaises(CommandError):
            self.run_fix('--apply', '--backup', str(self.backup))
        self.assertEqual(self.backup.read_text(), 'keep')
        CoinIssue.objects.order_by('pk').last().delete()
        with self.assertRaises(CommandError):
            self.run_fix()
        self.assertEqual(CoinIssue.objects.filter(variety=PLAN[0]['new']).count(), 0)

    def test_sources_and_import(self):
        data = Path(__file__).resolve().parents[1] / 'apps/products/data'
        coins = {}
        for file in ('luxembourg-euro-2002-2026', 'malta-euro-2008-2026', 'belgium-baudouin-i-1948-1993'):
            for coin in json.loads((data / (file+'.json')).read_text(encoding='utf-8'))['coins']:
                key = tuple(coin[k] for k in ('country','period','currency','denomination','catalog_number'))
                coins[key] = coin['issues']
        for r, issue in zip(PLAN, CoinIssue.objects.order_by('pk')):
            key = tuple(r['key'])
            lookup = dict(year=r['year'], mint=r['mint'], variety=r['new'])
            actual = dict(lookup, variety=current_label(key, lookup))
            matches = [i for i in coins[key] if all(i.get(k, '') == v for k,v in actual.items())]
            self.assertEqual(len(matches), 1)
            self.assertTrue(r['amounts'].items() <= matches[0]['fields'].items())
            with self.assertRaises(ValueError):
                guard_import(issue.coin_type, key, lookup)
        self.run_fix('--apply', '--backup', str(self.backup))
        guard_import(issue.coin_type, key, lookup)
        with self.assertRaises(ValueError):
            guard_import(issue.coin_type, key, dict(lookup, variety=r['old']))

    def test_mintage_and_manual_note_block_batch(self):
        item = CoinIssue.objects.order_by('pk').last()
        for change in (dict(mintage_note='Моя заметка'), dict(mintage_note='', mintage_bu=1)):
            CoinIssue.objects.filter(pk=item.pk).update(**change)
            with self.assertRaises(CommandError):
                self.run_fix('--apply', '--backup', str(self.backup))
            self.assertFalse(self.backup.exists())
            self.assertEqual(CoinIssue.objects.order_by("pk").first().variety, PLAN[0]['old'])


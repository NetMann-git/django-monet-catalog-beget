from uuid import uuid4
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import json

from django.contrib.auth import get_user_model
from django.core.management import call_command, CommandError
from django.test import TestCase

from apps.products.models import Country, Period, CurrencySystem, Denomination, CoinType, CoinIssue, CoinSpecimen, CoinIssueWish
from apps.products.models.coin_helper import CoinHelper, HelperGoal, HelperHold
from apps.products.plan457 import PLAN, guard457
from apps.products.management.commands.merge_issues457 import locate, snapshot


class MergeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for g in PLAN:
            country, period, currency, nominal, number = g['key']
            c,_ = Country.objects.get_or_create(slug=country,name=country)
            p,_ = Period.objects.get_or_create(country=c,slug=period,name=period)
            s,_ = CurrencySystem.objects.get_or_create(period=p,name=currency,slug=currency)
            d,_ = Denomination.objects.get_or_create(currency_system=s,name=nominal,slug=nominal)
            coin,_ = CoinType.objects.get_or_create(denomination=d,catalog_number=number,title=number,category='1')
            for i in g['before']:
                CoinIssue.objects.create(coin_type=coin,year=g['year'],mint=g['mint'],variety=i['variety'],**i['fields'])
        cls.user=get_user_model().objects.create_user(username='owner')
        cls.helper=CoinHelper.objects.create(owner=cls.user,name='friend')
        cls.first,cls.second=list(CoinIssue.objects.order_by('pk'))[-2:]
        for i,issue in enumerate([cls.first,cls.second]):
            CoinSpecimen.objects.create(owner=cls.user,issue=issue,notes='Не менять',sync_uuid=uuid4(),finish='UNC' if not i else '')
            CoinIssueWish.objects.create(owner=cls.user,issue=issue,priority=1+i)
            HelperHold.objects.create(helper=cls.helper,issue=issue,quantity=3+i,trip=2,packed=True)

    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file=Path(tmp.name)/'backup.json'

    def command(self,*args):
        buf=StringIO()
        call_command('merge_issues457',*args,stdout=buf)
        return buf.getvalue()

    def apply(self):
        return self.command('--apply','--backup',str(self.file))

    def test_bad_signature(self):
        self.apply()
        data=json.loads(self.file.read_text())
        data['snapshot']+='x'
        self.file.write_text(json.dumps(data))
        with self.assertRaises(CommandError):
            self.command('--restore',str(self.file),'--apply')

    def test_roundtrip(self):
        before=snapshot(locate())
        self.assertIn('К удалению наборных строк 2',self.command())
        self.assertEqual(before,snapshot(locate()))
        self.apply()
        self.assertEqual(CoinIssue.objects.count(),2)
        self.assertEqual(CoinIssueWish.objects.get().priority,2)
        self.assertEqual(HelperGoal.objects.get().quantity,2)
        h=HelperHold.objects.get()
        self.assertEqual((h.quantity,h.trip,h.packed),(7,4,True))
        self.assertEqual(list(CoinSpecimen.objects.order_by('pk').values_list('issue_id','finish')),
                         [(self.first.pk,'UNC'),(self.first.pk,'')])
        self.assertIn('К изменению 0',self.apply())
        self.command('--restore',str(self.file),'--apply')
        self.assertEqual(before,snapshot(locate()))

    def test_unlimited_and_stale(self):
        for i,n in [(self.first,2),(self.second,0)]:
            HelperGoal.objects.create(owner=self.user,issue=i,quantity=n)
        self.apply()
        self.assertEqual(HelperGoal.objects.get().quantity,0)
        CoinIssueWish.objects.update(priority=3)
        with self.assertRaises(CommandError):
            self.command('--restore',str(self.file),'--apply')

    def test_contradiction_rolls_back(self):
        HelperHold.objects.filter(issue=self.second).update(packed=False)
        old=snapshot(locate())
        with self.assertRaises(CommandError):
            self.apply()
        self.assertFalse(self.file.exists())
        self.assertEqual(old,snapshot(locate()))

    def test_protect(self):
        CoinIssue.objects.filter(pk=self.second.pk).update(mintage_bu=1)
        with self.assertRaises(CommandError):
            self.apply()
        self.assertFalse(self.file.exists())

    def test_catalog_and_guard(self):
        path=Path(__file__).resolve().parents[1]/'apps/products/data/israel-state-1960-1980.json'
        coins=json.loads(path.read_text(encoding='utf-8'))['coins']
        self.assertEqual(sum(len(c['issues']) for c in coins),224)
        for g in PLAN:
            c,=[c for c in coins if c['catalog_number']==g['key'][-1]]
            self.assertEqual([i for i in c['issues'] if i['year']==g['year']],g['after'])
            with self.assertRaises(ValueError):
                guard457(g['key'],g['before'][1])
            guard457(g['key'],g['after'][0])
            guard457(g['key'],dict(g['before'][1],year=1965))

    def test_single_links_and_explicit_grade(self):
        CoinIssueWish.objects.filter(issue=self.first).delete()
        HelperHold.objects.filter(issue=self.first).delete()
        CoinSpecimen.objects.filter(issue=self.second).update(finish='Proof')
        before=snapshot(locate())
        self.apply()
        self.assertEqual(CoinIssueWish.objects.get().issue,self.first)
        self.assertEqual(HelperHold.objects.get().issue,self.first)
        self.assertTrue(CoinSpecimen.objects.filter(issue=self.first,finish='Proof').exists())
        self.assertFalse(CoinIssue.objects.filter(mintage_bu_unknown=True).exists())
        self.command('--restore',str(self.file),'--apply')
        self.assertEqual(before,snapshot(locate()))

from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import json

from django.contrib.auth import get_user_model
from django.core.management import call_command, CommandError
from django.test import TestCase

from apps.products.models import Country, Period, CurrencySystem, Denomination, CoinType, CoinIssue, CoinSpecimen, CoinIssueWish
from apps.products.models.coin_helper import CoinHelper, HelperGoal, HelperHold
from apps.products.plan449 import PLAN, guard449
from apps.products.management.commands.merge_issues449 import locate, snapshot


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
            CoinSpecimen.objects.create(owner=cls.user,issue=issue,notes='Не менять',finish='UNC' if not i else '')
            CoinIssueWish.objects.create(owner=cls.user,issue=issue,priority=1+i)
            HelperHold.objects.create(helper=cls.helper,issue=issue,quantity=3+i,trip=2,packed=True)

    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file=Path(tmp.name)/'backup.json'

    def command(self,*args):
        buf=StringIO()
        call_command('merge_issues449',*args,stdout=buf)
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
        self.assertIn('Переименований 111',self.command())
        self.assertEqual(before,snapshot(locate()))
        self.apply()
        self.assertEqual(CoinIssue.objects.count(),121)
        self.assertEqual(CoinIssueWish.objects.get().priority,2)
        self.assertEqual(HelperGoal.objects.get().quantity,2)
        h=HelperHold.objects.get()
        self.assertEqual((h.quantity,h.trip,h.packed),(7,4,True))
        self.assertEqual(list(CoinSpecimen.objects.order_by('pk').values_list('issue_id','finish')),
                         [(self.first.pk,'UNC'),(self.first.pk,'BU')])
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

    def test_catalog(self):
        path=Path(__file__).resolve().parents[1]/'apps/products/data'
        coins={}
        for name in ['malta-euro-2008-2026','luxembourg-euro-2002-2026','slovenia-euro-2007-2026']:
            for c in json.loads((path/(name+'.json')).read_text(encoding='utf-8'))['coins']:
                coins[tuple(c[k] for k in ('country','period','currency','denomination','catalog_number'))]=c['issues']
        for g,state,rows in locate():
            key=tuple(g['key'])
            self.assertEqual([i for i in coins[key] if i['year']==g['year'] and i.get('mint','')==g['mint']],g['after'])
            with self.assertRaises(ValueError):
                guard449(rows[0].coin_type,key,dict(g,variety=g['after'][0]['variety']))
        self.apply()
        for g,state,rows in locate():
            key=tuple(g['key'])
            guard449(rows[0].coin_type,key,dict(g,variety=g['after'][0]['variety']))
            with self.assertRaises(ValueError):
                guard449(rows[0].coin_type,key,dict(g,variety=g['before'][0]['variety']))

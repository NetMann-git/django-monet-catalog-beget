import json
from pathlib import Path
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.db import connection
import test_catalog_quality as base
from apps.products.models import Country, Period, CurrencySystem, Denomination, CoinType, CoinIssue
from apps.products.quality_corrections import corrections, CHECKS, MERGES, ISRAEL, RULES, NAMES


def make_type(key):
    country, period, currency, nominal, number = key
    c,_ = Country.objects.get_or_create(slug=country,name=country)
    p,_ = Period.objects.get_or_create(country=c,slug=period,name=period)
    s,_ = CurrencySystem.objects.get_or_create(period=p,name=currency,slug=currency)
    d,_ = Denomination.objects.get_or_create(currency_system=s,name=nominal,slug=nominal)
    return CoinType.objects.get_or_create(denomination=d,catalog_number=number,title=number,
        category=CoinType.Category.COLLECTOR if country=='austria' else '1')[0]


def check():
    return {r['step']:r for r in corrections()}


class Rules(TestCase):
    @classmethod
    def setUpTestData(cls):
        keys = {(tuple(r['key']), r['year']) for _,_,rules,_ in CHECKS for r in rules}
        for filename in ['israel-state-1960-1980','luxembourg-euro-2002-2026','malta-euro-2008-2026',
                         'slovenia-euro-2007-2026','belgium-baudouin-i-1948-1993']:
            file = Path('apps/products/data') / (filename+'.json')
            for c in json.loads(file.read_text(encoding='utf-8-sig'))['coins']:
                key = tuple(c[f] for f in ('country','period','currency','denomination','catalog_number'))
                for i in c['issues']:
                    if (key,i['year']) in keys:
                        CoinIssue.objects.create(coin_type=make_type(key),year=i['year'],mint=i.get('mint',''),
                                                variety=i.get('variety',''),**i['fields'])
        for r in CHECKS[-1][2]:
            CoinIssue.objects.create(coin_type=make_type(r['key']),year=2024,title="5 евро")

    def test_current(self):
        with CaptureQueriesContext(connection) as queries:
            result = check()
        self.assertEqual([r['ok'] for r in result.values()],[41,50,11,2,2],
                         [r['problems'][:1] for r in result.values()])
        self.assertFalse(any(q['sql'].upper().startswith(('INSERT','UPDATE','DELETE')) for q in queries))
        self.assertEqual(sum(q['sql'].upper().startswith('SELECT') for q in queries),2)

    def test_reverted(self):
        for r in MERGES + ISRAEL:
            t=make_type(r['key'])
            t.issues.filter(year=r['year'],mint=r['mint']).delete()
            for item in r['before']:
                CoinIssue.objects.create(coin_type=t,year=r['year'],mint=r['mint'],
                                         variety=item['variety'],**item['fields'])
        result=check()
        self.assertEqual(result['449']['old'],50)
        self.assertEqual(result['457']['old'],2)
        self.assertEqual(result['447']['ok'],41)

    def test_changed_mintage(self):
        r=ISRAEL[0]
        make_type(r['key']).issues.filter(year=r['year']).update(mintage_unc=1)
        self.assertEqual(check()['457']['review'],1)

    def test_set_missing(self):
        r=RULES[0]
        make_type(r['key']).issues.filter(year=r['year'],variety=r['child']).delete()
        self.assertEqual(check()['450']['review'],1)

    def test_old_label(self):
        r=NAMES[0]
        make_type(r['key']).issues.filter(year=r['year'],mint=r['mint'],variety=r['new']).update(variety=r['old'])
        self.assertEqual(check()['447']['old'],1)


@override_settings(DEBUG=True,ALLOWED_HOSTS=['localhost'],MOONETA_SYNC_CLIENT_DIR='test')
class History(TestCase):
    setUp=base.Center.setUp

    def test_saved(self):
        response=self.client.post(self.url,dict(action='scan'),follow=True)
        self.assertContains(response,'Состояние исправлений')
        t=make_type(CHECKS[-1][2][0]['key'])
        CoinIssue.objects.create(coin_type=t,year=2024,title='5 евро')
        response=self.client.get(self.url)
        self.assertEqual(response.context['archived_corrections'][-1]['ok'],0)
        self.assertEqual(response.context['corrections'][-1]['ok'],1)
        self.assertContains(response,'Карточка типа',count=0)

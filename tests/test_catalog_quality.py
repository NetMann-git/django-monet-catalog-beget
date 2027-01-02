from tempfile import TemporaryDirectory
from io import BytesIO
from django.contrib.auth import get_user_model
from django.test import TestCase, SimpleTestCase, override_settings, Client
from django.urls import reverse
from openpyxl import load_workbook
from apps.products.catalog_quality import check_payload
from apps.products.models import Country, Period, CurrencySystem, Denomination, CoinType, CoinIssue


class Engine(SimpleTestCase):
    def test_rules(self):
        c=dict(country='il',period='state',currency='il',denomination='a',catalog_number='A',
               fields=dict(category='1',source_url='bad',diameter_mm=-1),period_years='1960–1980',
               issues=[dict(year=1960,fields=dict(mintage_unc=1)),
                       dict(year=1960,variety='BU',fields=dict(mintage_bu_unknown=True)),
                       dict(year=1981,variety='Строка 1',fields=dict(mintage=0)),
                       dict(year=1981,variety='Строка 1')])
        codes={x['code'] for x in check_payload({'coins':[c,c]})}
        self.assertTrue({'duplicate','type_duplicate','technical','finish','url','size','gap','years',
                         'obverse','reverse','metal','amount'}<=codes)
        c['photos']={'obverse_reverse':{'path':'x.jpg'}}
        c['issues'][1]['variety']='Коллекционный набор'
        codes={x['code'] for x in check_payload({'coins':[c]},lambda p:False)}
        self.assertIn('missing_file',codes)
        self.assertFalse(codes & {'obverse','reverse','finish'})

    def test_schema(self):
        for v in [None,{},dict(coins=[None]),dict(coins=[{}])]:
            self.assertEqual(check_payload(v)[0]['level'],'error')


@override_settings(DEBUG=True,ALLOWED_HOSTS=['localhost','testserver'],MOONETA_SYNC_CLIENT_DIR='test')
class Center(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg=override_settings(CATALOG_QUALITY_DIR=tmp.name)
        cfg.enable()
        self.addCleanup(cfg.disable)
        self.user=get_user_model().objects.create_superuser(username='admin',password='test')
        self.client=Client(HTTP_HOST='localhost')
        self.client.force_login(self.user)
        self.url=reverse('admin:catalog_quality')
        c=Country.objects.create(slug='il',name='Израиль')
        p=Period.objects.create(country=c,slug='state',name='Период')
        s=CurrencySystem.objects.create(period=p,name='lira',slug='lira')
        d=Denomination.objects.create(currency_system=s,name='lira',slug='lira')
        self.coin=CoinType.objects.create(denomination=d,catalog_number='=1+1',title='<test>',category='1')
        CoinIssue.objects.create(coin_type=self.coin,year=1965,title='1')

    def test_access(self):
        self.assertContains(self.client.get(reverse('admin:index')),self.url)
        self.assertEqual(self.client.get(self.url,REMOTE_ADDR='192.168.1.1').status_code,404)
        self.assertEqual(self.client.get(self.url,HTTP_HOST='testserver').status_code,404)
        with override_settings(DEBUG=False):
            self.assertEqual(self.client.get(self.url).status_code,404)
        self.user.is_superuser=False
        self.user.save()
        self.assertEqual(self.client.get(self.url).status_code,404)

    def test_history(self):
        self.assertContains(self.client.get(self.url),'первую проверку')
        response=self.client.post(self.url,dict(action='scan'),follow=True)
        self.assertEqual(response.status_code,200)
        page=self.client.get(self.url+'?code=metal')
        token=page.context['page'][0]['token']
        self.client.post(self.url,dict(action='mark',token=token))
        self.client.post(self.url,dict(action='scan'))
        self.assertEqual(len(self.client.get(self.url+'?code=metal').context['page']),0)
        self.coin.title='Другая'
        self.coin.save()
        self.client.post(self.url,dict(action='scan'))
        self.assertEqual(len(self.client.get(self.url+'?code=metal').context['page']),1)
        self.assertEqual(len(self.client.get(self.url+'?run=1&state=checked').context['page']),1)
        self.client.post(self.url+'?run=1',dict(action='undo',token=token))
        self.assertEqual(len(self.client.get(self.url+'?run=1&state=checked').context['page']),0)
        self.assertEqual(CoinIssue.objects.count(),1)

    def test_exports(self):
        self.client.post(self.url,dict(action='scan'))
        self.assertContains(self.client.get(self.url+'?format=html'),'&lt;test&gt;')
        data=self.client.get(self.url+'?format=xlsx&code=metal').content
        sheet=load_workbook(BytesIO(data)).active
        self.assertEqual(sheet.max_row,2)
        self.assertEqual(sheet['E2'].data_type,'s')
        self.assertEqual(self.client.post(self.url,dict(action='mark',token='wrong')).status_code,400)

    def test_collection_and_filters(self):
        CoinIssue.objects.create(coin_type=None,year=1900,title='Orphan')
        self.client.post(self.url,dict(action='scan'))
        self.assertEqual(len(self.client.get(self.url+'?code=link').context['page']),1)
        self.assertEqual(len(self.client.get(self.url,{'country':'Израиль','code':'link'}).context['page']),0)
        self.assertEqual(self.client.get(self.url+'?run=999999').status_code,404)

    def test_csrf(self):
        client=Client(enforce_csrf_checks=True,HTTP_HOST='localhost')
        client.force_login(self.user)
        self.assertEqual(client.post(self.url,dict(action='scan')).status_code,403)

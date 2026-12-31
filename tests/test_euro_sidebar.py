from django.test import TestCase
from django.urls import reverse

from apps.products.coin_directory import catalog_country_groups
from apps.products.models import Country, Period, CurrencySystem, Denomination, CoinType


class EuroSidebarTests(TestCase):
    def setUp(self):
        Country.objects.create(slug='eu',name='Европейский союз')
        at=Country.objects.create(slug='austria',name='Австрия')
        de=Country.objects.create(slug='germany',name='Германия')
        for country,num,name,metal in [
            (at,311,'Европейский союз (Евро)','Бронза'),
            (de,1,'Европейский союз (Евро)','Медь'),
            (at,42,'Старый период','Бронза'),
        ]:
            period=Period.objects.create(country=country,slug=f'ucoin-{num}',name=name,catalog_years='2002 - 2027')
            currency=CurrencySystem.objects.create(period=period,slug='unit',name='Валюта')
            denom=Denomination.objects.create(currency_system=currency,name='1',slug='one')
            CoinType.objects.create(denomination=denom,title='Монета',category='1',metal=metal)

    def test_sidebar(self):
        page=self.client.get('/coins/austria/coin-311/')
        self.assertEqual(page.status_code,200)
        body=page.content.decode().split('data-coin-country="Европейский союз">')[1].split('</details>')[0]
        self.assertIn('Типов монет: </span>2',body)
        self.assertNotIn('Периодов пока нет',body)
        self.assertIn('/coins/austria/coin-311/" aria-current="page"',body)
        self.assertIn('/coins/germany/coin-1/',body)
        self.assertIn('Австрия<small>2002 - 2027',body)
        self.assertLess(body.index('Австрия'),body.index('Германия'))
        self.assertNotIn('/coins/eu/',body)
        self.assertNotIn('coin-42',body)
        self.assertEqual(CoinType.objects.count(),3)

    def test_directory_filters(self):
        page=self.client.get(reverse('coin_directory'),{'metal':'Медь'})
        countries=page.context['unassigned']
        eu=next(c for c in countries if c.slug=='eu')
        self.assertEqual(eu.coin_count,1)
        self.assertEqual([p.country.slug for p in eu.catalog_periods],['germany'])
        self.assertContains(page,'/coins/germany/coin-1/')
        self.assertNotContains(page,'/coins/austria/coin-311/')

    def test_sidebar_uses_prefetched_periods(self):
        from django.template.loader import render_to_string
        groups,others=catalog_country_groups(True)
        eu=next(c for c in others if c.slug=='eu')
        with self.assertNumQueries(0):
            render_to_string('coins/_navigation_periods.html',{'country':eu})

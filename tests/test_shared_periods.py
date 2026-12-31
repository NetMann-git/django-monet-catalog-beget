from django.test import TestCase
from django.urls import reverse

from apps.products.coin_directory import catalog_country_groups, catalog_filters
from apps.products.models import Country, Period, CurrencySystem, Denomination, CoinType, CoinIssue
from apps.products.shared_periods import geography, links


class SharedPeriodTests(TestCase):
    def period(self,country,number,years=''):
        c,_ = Country.objects.get_or_create(slug=country,defaults={'name':country})
        return Period.objects.create(country=c,name='Period '+number,slug='ucoin-'+number,catalog_years=years)

    def coin(self,p,year,title):
        currency,_=CurrencySystem.objects.get_or_create(period=p,name='Динар',slug='dinar')
        d,_=Denomination.objects.get_or_create(currency_system=currency,name='1 динар',slug='one')
        coin=CoinType.objects.create(denomination=d,title=title,category='1',metal='Бронза')
        CoinIssue.objects.create(coin_type=coin,year=year,title=title)
        return coin

    def test_yugoslavia(self):
        src=self.period('yugoslavia','124')
        local=self.period('serbia','124')
        Country.objects.create(slug='montenegro',name='Черногория')
        self.period('croatia','124')
        coin=self.coin(src,1995,'Общий динар')
        for slug in ['serbia','montenegro','yugoslavia']:
            url='/coins/'+slug+'/coin-124/'
            page=self.client.get(url)
            self.assertEqual(page.status_code,200)
            self.assertEqual(page.context['period'].country.slug,slug)
            self.assertEqual(page.context['cards'][0]['coin'],coin)
            self.assertEqual(page.context['issue_years'],[1995])
            self.assertEqual(page.context['metals'],['Бронза'])
            result=self.client.get(url,dict(year='1995',denomination=coin.denomination_id,
                metal='Бронза',q='динар'),HTTP_X_CATALOG_MODE='replace')
            self.assertContains(result,'Общий динар')
            self.assertEqual(list(catalog_filters({'country':slug})[0]),[coin])
        self.assertEqual(self.client.get('/coins/croatia/coin-124/').context['cards'],[])
        self.assertEqual(self.client.get('/coins/russia/coin-124/').status_code,404)
        self.assertEqual(CoinType.objects.count(),1)
        self.assertEqual(Period.objects.count(),3)
        response=self.client.get(reverse('coin_directory'),dict(metal='Бронза'))
        self.assertContains(response,'/coins/serbia/coin-124/')
        self.assertContains(response,'/coins/montenegro/coin-124/')
        self.assertNotContains(response,'/coins/croatia/coin-124/')
        own=self.coin(local,1996,'Свой динар')
        self.assertEqual(list(catalog_filters({'country':'serbia'})[0]),[own])

    def test_ussr(self):
        for number in ['32','64']:
            self.assertEqual(len(geography()[0]['ucoin-'+number]),16)
        p=self.period('ussr','64','1924 - 1958')
        self.period('estonia','64','1940 - 1958')
        self.period('ukraine','64','1924 - 1958')
        earlier=self.coin(p,1935,'Ранний')
        later=self.coin(p,1950,'Поздний')
        page=self.client.get('/coins/estonia/coin-64/')
        self.assertEqual(page.context['issue_years'],[1950])
        self.assertEqual([x['coin'] for x in page.context['cards']],[later])
        self.assertEqual(list(catalog_filters({'country':'estonia'})[0]),[later])
        self.assertCountEqual(catalog_filters({'country':'ukraine'})[0],[earlier,later])
        counts={c.slug:c.coin_count for c in catalog_country_groups(True)[1]}
        self.assertEqual(counts,dict(ussr=2,estonia=1,ukraine=2))

    def test_source_on_successor_and_no_euro_sharing(self):
        self.period('czechoslovakia','35')
        self.period('slovakia','35')
        src=self.period('czech_republic','35')
        self.coin(src,1992,'Крона')
        self.assertEqual(links()['slovakia']['ucoin-35'].source,src.pk)
        self.assertEqual(links()['czechoslovakia']['ucoin-35'].source,src.pk)
        self.period('france','311')
        self.coin(self.period('austria','311'),2002,'Евро')
        self.assertFalse(links('ucoin-311'))

    def test_all_historical_links_follow_fixture(self):
        groups, historical = geography()
        for slug,members in groups.items():
            issuer=sorted(historical.intersection(members))[0]
            p=self.period(issuer,slug.split('-')[1],members[issuer]['years'])
            self.coin(p,1990,'Example')
        with self.assertNumQueries(2):
            mapping=links()
        for slug,members in groups.items():
            issuer=sorted(historical.intersection(members))[0]
            for country in members:
                if country!=issuer:
                    self.assertIn(slug,mapping[country])

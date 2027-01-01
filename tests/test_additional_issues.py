from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command, CommandError
from django.test import TestCase

from apps.products.models import Country, Period, CurrencySystem, Denomination, CoinType, CoinIssue, CoinSpecimen, CoinIssueWish
from django.urls import reverse
from apps.products.templatetags.additional_issues import RULES, additional_groups, set_label


class AdditionalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for g in RULES:
            country, period, currency, nominal, number = g['key']
            c,_ = Country.objects.get_or_create(slug=country,name=country)
            p,_ = Period.objects.get_or_create(country=c,slug=period,name=period)
            s,_ = CurrencySystem.objects.get_or_create(period=p,name=currency,slug=currency)
            d,_ = Denomination.objects.get_or_create(currency_system=s,name=nominal,slug=nominal)
            coin,_ = CoinType.objects.get_or_create(denomination=d,catalog_number=number,title=number,category='1')
            for kind in ('parent','child'):
                CoinIssue.objects.create(coin_type=coin,year=g['year'],mint=g['mint'],variety=g[kind],title=number)
        cls.user=get_user_model().objects.create_user(username='owner')
        cls.base,cls.child=CoinIssue.objects.order_by('pk')[:2]
        cls.url=reverse('coin_type',args=[cls.base.coin_type_id])

    def test_check(self):
        out=StringIO()
        call_command('check_additional_issues',stdout=out)
        self.assertIn('11 из 11',out.getvalue())
        self.assertEqual(CoinIssue.objects.count(),22)
        self.assertEqual(sum(r['year']==1965 for r in RULES),5)

    def test_guest(self):
        page=self.client.get(self.url)
        self.assertContains(page,'Дополнительные выпуски (1)')
        self.assertContains(page,'KM MS22')
        self.assertContains(page,f'%23issue-{self.child.pk}')
        self.assertContains(page,f'id="issue-{self.child.pk}"',count=1)

    def test_independent(self):
        self.client.force_login(self.user)
        for obj,action in [(self.child,'wish'),(self.base,'add')]:
            response=self.client.post(self.url,dict(issue=obj.pk,action=action,expected_count=0,response='collection_controls'))
            self.assertEqual(response.status_code,200)
        page=self.client.get(self.url)
        self.assertContains(page,f'name="issue" value="{self.child.pk}"')
        self.assertEqual(CoinSpecimen.objects.get().issue,self.base)
        self.assertEqual(CoinIssueWish.objects.get().issue,self.child)
        self.assertIn('Specimen',set_label(self.child))
        self.client.post(self.url,dict(issue=self.child.pk,action='add',expected_count=0))
        self.assertEqual(CoinSpecimen.objects.filter(issue=self.child).count(),1)
        self.assertEqual(CoinSpecimen.objects.filter(issue=self.base).count(),1)

    def test_missing(self):
        self.base.delete()
        self.assertNotContains(self.client.get(self.url),'data-additional')
        self.assertContains(self.client.get(self.url),'Коллекционный набор')
        with self.assertRaises(CommandError):
            call_command('check_additional_issues',stdout=StringIO(),stderr=StringIO())

    def test_other_year(self):
        self.child.year=1964
        self.assertEqual(len(additional_groups(self.base.coin_type,[self.base,self.child])['rows']),2)
        self.assertEqual(set_label(self.child),self.child.variety)

from datetime import timedelta
from urllib.parse import urlsplit

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.products.models import (
    CoinHelper, CoinIssue, CoinSpecimen, CoinType, Country, CurrencySystem, Denomination, Period,
)


@override_settings(SITE_URL="https://mooneta.ru")
class HelperTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username="owner")
        self.other = get_user_model().objects.create_user(username="second")
        self.client.force_login(self.owner)
        self.url = reverse("coin_helpers")
        self.denom, self.issue = self.catalog("Германия", "de", "1 евро", 2018)
        self.other_denom, self.hidden = self.catalog("Польша", "pl", "2 злотых", 2021)
        self.held = CoinIssue.objects.create(coin_type=self.issue.coin_type, year=2020, title="Уже есть")
        self.coin = CoinSpecimen.objects.create(owner=self.owner, issue=self.held,
                                               notes="секрет", storage_location="личный сейф")
        self.helper = CoinHelper.objects.create(owner=self.owner, name="Андрей", role="helper")
        self.helper.denominations.add(self.denom)
        self.edit = reverse("coin_helper_edit", args=[self.helper.pk])
        self.guest = Client()

    def catalog(self, country, slug, name, year):
        c = Country.objects.create(name=country, slug=slug)
        p = Period.objects.create(country=c, name="Республика", slug="coin-1", catalog_years="2002–2026")
        system = CurrencySystem.objects.create(period=p, name="Система", slug="first")
        d = Denomination.objects.create(currency_system=system, name=name, slug="one")
        typ = CoinType.objects.create(denomination=d, title=name, category="1")
        return d, CoinIssue.objects.create(coin_type=typ, year=year, title="Выпуск " + slug,
                                          denomination=name, issuer=country, mint="F")

    def issue_link(self):
        response = self.client.post(self.edit, {"action": "issue"})
        link = urlsplit(response.context["link"])
        self.assertEqual(link.netloc, "mooneta.ru")
        self.assertNotContains(self.client.get(self.edit), link.fragment)
        self.helper.refresh_from_db()
        self.assertNotEqual(self.helper.invite_hash, link.fragment)
        return link

    def join(self):
        link = self.issue_link()
        self.assertNotContains(self.guest.get(link.path), "Выпуск de")
        response = self.guest.post(link.path, {"action": "join", "invite": link.fragment})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.cookies["mooneta_guest"]["httponly"])
        self.assertTrue(response.cookies["mooneta_guest"]["secure"])
        self.path = link.path
        return link

    def test_owner_create_edit(self):
        self.assertContains(self.client.get(self.url), "Андрей")
        page = self.client.get(self.url+"?new=1")
        self.assertContains(page, "Германия")
        self.assertContains(page, "Польша")
        values = dict(action="save", name="Мария", role="observer")
        self.assertContains(self.client.post(self.url, values), "хотя бы один номинал")
        self.assertEqual(CoinHelper.objects.count(), 1)
        values["denominations"] = [self.denom.pk, self.other_denom.pk]
        self.assertEqual(self.client.post(self.url, values).status_code, 302)
        self.assertEqual(CoinHelper.objects.get(name="Мария").denominations.count(), 2)
        values.update(denominations=["99999999"])
        self.client.post(self.edit, values)
        self.helper.refresh_from_db()
        self.assertEqual(self.helper.name, "Андрей")

    def test_isolation(self):
        self.assertEqual(Client().get(self.url).status_code, 302)
        self.client.force_login(self.other)
        self.assertNotContains(self.client.get(self.url), "Андрей")
        self.assertEqual(self.client.get(self.edit).status_code, 404)
        for action in ("issue", "revoke", "save"):
            self.assertEqual(self.client.post(self.edit, {"action": action}).status_code, 404)

    def test_scope_and_one_use(self):
        link = self.join()
        stranger = Client()
        replay = stranger.post(link.path, {"action": "join", "invite": link.fragment})
        self.assertContains(replay, "Вход закрыт")
        page = self.guest.get(self.path)
        self.assertContains(page, "Выпуск de")
        self.assertIn("no-store", page["Cache-Control"])
        for text in ("Выпуск pl", "Польша", "секрет", "личный сейф", "Уже есть", "owner"):
            self.assertNotContains(page, text)
        self.assertEqual(self.guest.get(self.url).status_code, 302)
        for issue in (self.hidden, self.held):
            self.assertEqual(self.guest.post(self.path, dict(action="reserve", issue=issue.pk)).status_code, 404)
        self.assertFalse(self.helper.reserved.exists())

    def test_helper_mark_and_undo(self):
        self.join()
        for _ in range(2):
            self.assertEqual(self.guest.post(self.path, dict(action="reserve", issue=self.issue.pk)).status_code, 302)
        self.assertEqual(self.helper.reserved.count(), 1)
        self.assertContains(self.guest.get(self.path+"?list=saved"), "Выпуск de")
        self.assertNotContains(self.guest.get(self.path), "Выпуск de")
        self.assertContains(self.client.get(self.edit), "Выпуск de")
        self.guest.post(self.path, dict(action="undo", issue=self.issue.pk))
        self.assertFalse(self.helper.reserved.exists())
        self.assertEqual(CoinSpecimen.objects.count(), 1)

    def test_live_role_and_scope(self):
        self.join()
        self.client.post(self.edit, dict(action="save", role="observer", name="Андрей",
                                         denominations=[self.other_denom.pk]))
        page = self.guest.get(self.path)
        self.assertContains(page, "Выпуск pl")
        self.assertNotContains(page, "Выпуск de")
        self.assertNotContains(page, "Отложил")
        self.assertEqual(self.guest.post(self.path, dict(action="reserve", issue=self.hidden.pk)).status_code, 403)

    def test_reissue_revoke_expire(self):
        old = self.join()
        new = self.issue_link()
        self.assertNotEqual(new.fragment, old.fragment)
        self.assertNotContains(self.guest.get(self.path), "Выпуск de")
        self.assertEqual(self.guest.post(self.path, dict(action="reserve", issue=self.issue.pk)).status_code, 403)
        self.assertContains(self.guest.post(self.path, dict(action="join", invite=old.fragment)), "Вход закрыт")
        self.assertEqual(self.guest.post(self.path, dict(action="join", invite=new.fragment)).status_code, 302)
        self.client.post(self.edit, dict(action="revoke"))
        self.assertContains(self.guest.get(self.path), "Вход закрыт")
        self.join()
        CoinHelper.objects.update(expires=timezone.now()-timedelta(days=1))
        self.assertContains(self.guest.get(self.path), "Вход закрыт")

    def test_csrf_and_disabled_owner(self):
        link = self.issue_link()
        self.assertEqual(Client(enforce_csrf_checks=True).post(link.path,
                         dict(action="join", invite=link.fragment)).status_code, 403)
        self.join()
        self.owner.is_active = False
        self.owner.save()
        self.assertContains(self.guest.get(self.path), "Вход закрыт")

    def test_exact_denomination_and_second_period(self):
        currency = self.denom.currency_system
        another = Period.objects.create(country=currency.period.country, name="Другой период", slug="coin-2")
        other_system = CurrencySystem.objects.create(period=another, name="Другая система", slug="second")
        for system, name in [(currency, "2 евро"), (other_system, "1 евро")]:
            denom = Denomination.objects.create(currency_system=system, name=name, slug="two")
            typ = CoinType.objects.create(denomination=denom, title=name)
            CoinIssue.objects.create(coin_type=typ, title="Недоступный выпуск", denomination=name, year=2018)
        self.join()
        page = self.guest.get(self.path + "?q=2018")
        self.assertNotContains(page, "Недоступный выпуск")
        self.assertContains(page, "Выпуск de")
        CoinSpecimen.objects.create(owner=self.owner, issue=self.issue)
        self.assertNotContains(self.guest.get(self.path), "Выпуск de")

    def test_marks_are_independent(self):
        self.join()
        self.guest.post(self.path, dict(action="reserve", issue=self.issue.pk))
        second = CoinHelper.objects.create(owner=self.owner, name="Елена", role="helper")
        second.denominations.add(self.denom)
        self.helper = second
        self.edit = reverse("coin_helper_edit", args=[second.pk])
        self.guest = Client()
        self.join()
        self.assertContains(self.guest.get(self.path), "Выпуск de")
        self.assertNotContains(self.guest.get(self.path + "?list=saved"), "Выпуск de")

    def test_mobile_years_and_mints(self):
        self.join()
        create = CoinIssue.objects.create
        typ = self.issue.coin_type
        create(coin_type=typ, year=2018, title=self.issue.title, mint="A — Берлин")
        create(coin_type=typ, year=2018, title=self.issue.title, mint="F", variety="Вариант")
        create(coin_type=typ, year=2022, title="Новый выпуск")
        page = self.guest.get(self.path, {"denom": self.other_denom.pk})
        years = page.context["years"]
        self.assertEqual([y for y, _ in years], [2022, 2018])
        self.assertEqual(sorted(len(g["coins"]) for g in years[1][1]), [1, 2])
        self.assertContains(page, "Без знака")
        self.assertContains(page, "Берлин")
        self.assertNotContains(page, "Выпуск pl")
        self.assertEqual(page.context["need_count"], 4)

    def test_choose_denom(self):
        self.join()
        for value in (10, 2):
            d = Denomination.objects.create(currency_system=self.denom.currency_system,
                                            name=f"{value} евро", slug=str(value))
            self.helper.denominations.add(d)
            typ = CoinType.objects.create(denomination=d, title=d.name, category="1")
            CoinIssue.objects.create(coin_type=typ, year=2019, title=d.name)
        page = self.guest.get(self.path, {"denom": d.pk})
        self.assertEqual([i.name for i in page.context["denoms"]], ["1 евро", "2 евро", "10 евро"])
        self.assertEqual(page.context["active"], d)
        self.assertNotContains(page, self.issue.title)

    def test_quick_mark(self):
        self.join()

        def mark(issue, action="reserve"):
            return self.guest.post(self.path, {"action": action, "issue": issue.pk},
                                   HTTP_X_REQUESTED_WITH="XMLHttpRequest")

        for issue in (self.hidden, self.held):
            self.assertEqual(mark(issue).status_code, 404)
        for _ in range(2):
            self.assertEqual(mark(self.issue).json(), {"id": self.issue.pk, "marked": True})
        page = self.guest.get(self.path, {"list": "saved"})
        self.assertEqual(page.context["saved_count"], 1)
        self.assertEqual(page.context["need_count"], 0)
        self.assertFalse(mark(self.issue, "undo").json()["marked"])
        self.helper.role = "observer"
        self.helper.save()
        self.assertNotContains(self.guest.get(self.path), 'id="hy-actions"')
        self.assertEqual(mark(self.issue).status_code, 403)
        self.assertFalse(self.helper.reserved.exists())

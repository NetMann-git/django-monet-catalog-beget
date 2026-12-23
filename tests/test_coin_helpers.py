from datetime import timedelta
from urllib.parse import urlsplit

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.products.models import (
    CoinHelper, CoinIssueWish, HelperGoal, HelperHold, CoinIssue, CoinSpecimen, CoinType, Country, CurrencySystem, Denomination, Period,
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
        for issue in (self.issue, self.hidden):
            CoinIssueWish.objects.create(owner=self.owner, issue=issue)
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
        response = self.client.post(self.edit, {"action": "issue"}, follow=True)
        link = urlsplit(response.context["link"])
        self.assertEqual(link.netloc, "mooneta.ru")
        self.assertContains(self.client.get(self.edit), link.fragment)
        self.assertNotContains(self.client.get(self.url), link.fragment)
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
        values = dict(action="save", name="Мария", role="observer", regular="on")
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

    def test_scope_and_multiple_devices(self):
        link = self.join()
        stranger = Client()
        replay = stranger.post(link.path, {"action": "join", "invite": link.fragment})
        self.assertEqual(replay.status_code, 302)
        self.assertNotEqual(stranger.cookies["mooneta_guest"].value, self.guest.cookies["mooneta_guest"].value)
        self.assertContains(stranger.get(self.path), "Выпуск de")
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
        self.client.post(self.edit, dict(action="save", role="observer", regular="on", name="Андрей",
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
        self.assertContains(self.guest.get(self.path), "Выпуск de")

    def test_marks_are_independent(self):
        self.join()
        self.guest.post(self.path, dict(action="reserve", issue=self.issue.pk))
        second = CoinHelper.objects.create(owner=self.owner, name="Елена", role="helper")
        second.denominations.add(self.denom)
        self.helper = second
        self.edit = reverse("coin_helper_edit", args=[second.pk])
        self.guest = Client()
        self.join()
        self.assertNotContains(self.guest.get(self.path), "Выпуск de")
        self.assertContains(self.guest.get(self.path + "?list=covered"), "Выпуск de")
        self.assertNotContains(self.guest.get(self.path + "?list=saved"), "Выпуск de")

    def test_shared_marks_and_revocation(self):
        old = self.join()
        phone = Client()
        join = dict(action="join", invite=old.fragment)
        self.assertEqual(phone.post(self.path, join).status_code, 302)
        phone.post(self.path, dict(action="reserve", issue=self.issue.pk))
        self.assertContains(self.guest.get(self.path+"?list=saved"), "Выпуск de")
        self.helper.refresh_from_db()
        self.assertIsNone(self.helper.expires)
        self.assertEqual(self.issue_link().path, old.path)
        for browser in (phone, self.guest):
            self.assertNotContains(browser.get(self.path+"?list=saved"), "Выпуск de")
            self.assertEqual(browser.post(self.path, dict(action="undo", issue=self.issue.pk)).status_code, 403)
            self.assertContains(browser.post(self.path, join), "Вход закрыт")
        link = urlsplit(self.client.get(self.edit).context["link"])
        for browser in (phone, self.guest):
            self.assertEqual(browser.post(self.path, dict(action="join", invite=link.fragment)).status_code, 302)
            self.assertContains(browser.get(self.path+"?list=saved"), "Выпуск de")
        self.client.post(self.edit, dict(action="revoke"))
        for browser in (phone, self.guest):
            self.assertContains(browser.get(self.path), "Вход закрыт")
            self.assertContains(browser.post(self.path, dict(action="join", invite=link.fragment)), "Вход закрыт")
        self.assertTrue(self.helper.reserved.filter(pk=self.issue.pk).exists())

    def test_legacy_and_token_separation(self):
        from apps.products.coin_helpers import digest
        from secrets import token_urlsafe
        old = token_urlsafe(32)
        path = reverse("coin_guest", args=[self.helper.public_id])
        CoinHelper.objects.update(invite_hash=digest(old), expires=timezone.now()+timedelta(days=1))
        self.assertEqual(self.guest.post(path, dict(action="join", invite=old)).status_code, 302)
        self.assertContains(Client().post(path, dict(action="join", invite=old)), "Вход закрыт")
        self.assertContains(self.guest.get(path), "Выпуск de")
        link = self.issue_link()
        self.assertNotContains(self.guest.get(path), "Выпуск de")
        self.guest.cookies["mooneta_guest"] = link.fragment
        self.assertNotContains(self.guest.get(path), "Выпуск de")
        self.assertContains(self.guest.post(path, dict(action="join", invite=self.helper.invite_hash)), "Вход закрыт")

    def test_mobile_years_and_mints(self):
        self.join()
        def create(**kwargs):
            CoinIssueWish.objects.create(owner=self.owner, issue=CoinIssue.objects.create(**kwargs))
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
            CoinIssueWish.objects.create(owner=self.owner, issue=CoinIssue.objects.create(coin_type=typ, year=2019, title=d.name))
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

    def quantity(self, expected, quantity):
        return self.guest.post(self.path, dict(action="quantity", issue=self.issue.pk,
                               expected=expected, quantity=quantity), HTTP_X_REQUESTED_WITH="XMLHttpRequest")

    def test_goal_and_conflicts(self):
        self.join()
        url = reverse("coin_collection_wishes")
        self.assertContains(self.client.get(url), "Помощникам")
        def set_goal(n):
            self.assertEqual(self.client.post(url, dict(action="helper_goal", quantity=n,
                                                         issue=self.issue.pk)).status_code, 302)
        set_goal(3)
        second = CoinHelper.objects.create(owner=self.owner, name="Второй")
        HelperHold.objects.create(helper=second, issue=self.issue, quantity=2)
        self.assertContains(self.guest.get(self.path), "Осталось 1")
        self.assertEqual(self.quantity(0, 1).json()["total"], 3)
        self.assertEqual(self.quantity(1, 2).status_code, 409)
        self.assertEqual(self.quantity(0, 1).status_code, 409)
        set_goal(0)
        self.assertEqual(self.quantity(1, 8).json()["quantity"], 8)
        self.assertEqual(self.quantity(8, 7).json()["total"], 9)
        set_goal(1)
        self.assertEqual(self.quantity(7, 6).status_code, 200)
        report = reverse("coin_helper_report")
        page = self.client.get(report, {"helper": second.pk})
        self.assertEqual(page.context["count"], 2)
        self.assertContains(page, "Несколько помощников")
        self.assertContains(page, "Сверх заявки")
        self.assertContains(self.client.get(reverse("coin_collection")), "У помощника")
        self.client.force_login(self.other)
        self.assertNotContains(self.client.get(report), "Второй")
        self.assertEqual(self.client.post(url, dict(action="helper_goal", quantity=42,
                                                   issue=self.issue.pk)).status_code, 404)

    def test_wish_scope_images_and_delete(self):
        self.join()
        typ = self.issue.coin_type
        typ.obverse_image = "coins/a.jpg"
        typ.reverse_image = "coins/b.jpg"
        typ.save()
        page = self.guest.get(self.path)
        for label in ("coins/a.jpg", "coins/b.jpg", "Фото периода"):
            self.assertContains(page, label)
        typ.category = "2"
        typ.save()
        self.helper.commemorative = False
        self.helper.save()
        self.assertEqual(self.quantity(0, 1).status_code, 404)
        self.helper.commemorative = True
        self.helper.save()
        self.assertNotContains(self.guest.get(self.path+"?kind=1"), "Выпуск de")
        self.assertEqual(self.quantity(0, 1).status_code, 200)
        CoinIssueWish.objects.filter(owner=self.owner).delete()
        self.assertNotContains(self.guest.get(self.path+"?list=saved"), "Выпуск de")
        self.assertEqual(self.quantity(1, 2).status_code, 404)
        self.assertContains(self.client.get(reverse("coin_helper_report")), "Нет в «Хочу»")
        self.assertEqual(self.client.post(self.edit, {"action":"delete"}).status_code, 400)
        self.client.post(self.edit, dict(action="delete", confirm=self.helper.public_id))
        self.assertContains(self.guest.get(self.path), "Вход закрыт")
        self.assertFalse(HelperHold.objects.exists())
        self.assertTrue(CoinSpecimen.objects.filter(pk=self.coin.pk).exists())

    def receipt_data(self, entries):
        self.report = reverse("coin_helper_report")
        return {"batch": self.client.get(self.report).context["batch"],
                "chosen": [row.pk for row, n in entries],
                **{f"take_{row.pk}": n for row, n in entries}}

    def test_partial_receipt_and_replay(self):
        self.join()
        item = HelperHold.objects.create(helper=self.helper, issue=self.issue, quantity=5)
        goal = HelperGoal.objects.create(owner=self.owner, issue=self.issue, quantity=5)
        data = self.receipt_data([(item, 2)])
        for _ in range(2):
            self.assertEqual(self.client.post(self.report, data).status_code, 302)
        item.refresh_from_db()
        goal.refresh_from_db()
        self.assertEqual((item.quantity, goal.quantity), (3, 3))
        self.assertContains(self.guest.get(self.path+"?mode=collected"), "3,00")
        coins = CoinSpecimen.objects.filter(owner=self.owner, issue=self.issue)
        self.assertEqual(len(set(coins.values_list("sync_uuid", flat=True))), 2)
        self.assertEqual(coins.count(), 2)
        self.assertIn(self.helper.name, coins.first().source)
        self.assertTrue(CoinIssueWish.objects.filter(issue=self.issue).exists())
        self.assertContains(self.client.get(reverse("coin_collection")), "Есть · 2 экз.")
        self.client.post(self.report, self.receipt_data([(item, 3)]))
        self.assertEqual(coins.count(), 5)
        self.assertFalse(HelperHold.objects.exists())
        self.assertFalse(HelperGoal.objects.exists())
        self.assertFalse(CoinIssueWish.objects.filter(issue=self.issue).exists())

    def test_receipt_all_or_nothing(self):
        a = HelperHold.objects.create(helper=self.helper, issue=self.issue, quantity=2)
        b = HelperHold.objects.create(helper=self.helper, issue=self.hidden, quantity=3)
        data = self.receipt_data([(a, 1), (b, 4)])
        self.client.post(self.report, data)
        data[f"take_{b.pk}"] = 1
        self.client.force_login(self.other)
        self.client.post(self.report, data)
        self.client.force_login(self.owner)
        b.quantity = 2
        b.save()
        self.client.post(self.report, data)
        self.assertEqual(CoinSpecimen.objects.count(), 1)
        a.refresh_from_db()
        self.assertEqual(a.quantity, 2)
        data = self.receipt_data([(a, 1), (b, 2)])
        data["chosen"].append(a.pk)
        self.client.post(self.report, data)
        self.assertEqual(CoinSpecimen.objects.count(), 1)

    def test_receipt_same_issue_and_unlimited(self):
        other = CoinHelper.objects.create(owner=self.owner, name="Второй")
        a = HelperHold.objects.create(helper=self.helper, issue=self.issue, quantity=3)
        b = HelperHold.objects.create(helper=other, issue=self.issue, quantity=2)
        c = HelperHold.objects.create(helper=other, issue=self.hidden, quantity=2)
        goal = HelperGoal.objects.create(owner=self.owner, issue=self.issue, quantity=6)
        HelperGoal.objects.create(owner=self.owner, issue=self.hidden, quantity=0)
        data = self.receipt_data([(a, 1), (b, 2), (c, 2)])
        self.client.post(self.report, data)
        goal.refresh_from_db()
        self.assertEqual(goal.quantity, 3)
        self.assertEqual(HelperHold.objects.get().quantity, 2)
        self.assertEqual(CoinSpecimen.objects.filter(issue=self.issue).count(), 3)
        self.assertEqual(CoinIssueWish.objects.filter(owner=self.owner).count(), 2)
        self.assertEqual(HelperGoal.objects.get(issue=self.hidden).quantity, 0)

    def test_bulk_goals_and_stale_wishes(self):
        url = reverse("coin_collection_wishes")
        page = self.client.get(url)
        self.assertContains(page, 'class="hb-choice"', count=2)
        data = dict(action="helper_goals", batch=page.context["batch"], quantity=7,
                    chosen=[self.issue.pk, self.hidden.pk])
        self.client.post(url, data)
        self.assertEqual(HelperGoal.objects.filter(quantity=7).count(), 2)
        data.update(unlimited="1")
        self.client.post(url, data)
        self.assertEqual(HelperGoal.objects.filter(quantity=7).count(), 2)
        data.update(batch=self.client.get(url).context["batch"])
        self.client.post(url, data)
        self.assertEqual(HelperGoal.objects.filter(quantity=0).count(), 2)
        data.update(batch=self.client.get(url).context["batch"])
        data.pop("unlimited")
        CoinIssueWish.objects.filter(issue=self.hidden).delete()
        self.client.post(url, data)
        self.assertEqual(HelperGoal.objects.filter(quantity=0).count(), 2)

    def euro_page(self):
        system = self.denom.currency_system
        system.slug = "euro"
        system.save()
        self.join()
        return self.path + "?mode=euro&value=100"

    def test_jubilee_only_guest(self):
        self.denom.name = "2 евро"
        self.denom.save()
        coin = self.issue.coin_type
        coin.category = "2"
        coin.save()
        self.helper.regular = False
        self.helper.commemorative = True
        self.helper.save()
        path = self.euro_page() + "&kind=jubilee&year=2018"
        self.assertContains(self.guest.get(path), "data-mint")
        data = dict(action="quantity", issue=self.issue.pk, quantity=1, expected=0)
        self.assertEqual(self.guest.post(path, data, HTTP_X_REQUESTED_WITH="XMLHttpRequest").json()["total"], 1)
        self.helper.commemorative = False
        self.helper.regular = True
        self.helper.save()
        self.assertNotContains(self.guest.get(path), "data-mint")
        self.assertEqual(self.guest.post(path, data).status_code, 404)

    def test_euro_guest_choices(self):
        path = self.euro_page()
        other = CoinIssue.objects.create(coin_type=self.issue.coin_type, year=2018, mint="A")
        page = self.guest.get(path + "&year=2018")
        rows = page.context["cards"][0]["choices"]
        self.assertEqual([(r["mint"], r["wanted"]) for r in rows], [("A", False), ("F", True)])
        self.assertNotContains(page, "личный сейф")
        self.assertNotContains(Client().get(path), "data-mint")
        self.assertNotContains(self.guest.get(reverse("euro_finder")+"?value=100"), "data-mint")
        data = dict(action="quantity", issue=other.pk, quantity=1, expected=0)
        self.assertEqual(self.guest.post(path, data).status_code, 404)
        data["issue"] = self.issue.pk
        self.assertEqual(self.guest.post(path, data, HTTP_X_REQUESTED_WITH="XMLHttpRequest").json()["total"], 1)
        self.assertEqual(self.guest.post(path, data).status_code, 409)
        data.update(quantity=2, expected=1)
        self.assertEqual(self.guest.post(path, data).status_code, 409)
        self.assertEqual(HelperHold.objects.get().quantity, 1)

    def test_euro_observer_and_scope(self):
        path = self.euro_page()
        self.helper.role = "observer"
        self.helper.save()
        self.assertContains(self.guest.get(path), 'data-write="0"')
        self.assertEqual(self.guest.post(path, dict(action="reserve", issue=self.issue.pk)).status_code, 403)
        self.helper.denominations.clear()
        page = self.guest.get(path)
        self.assertContains(page, "Вне вашего задания")
        self.assertNotContains(page, "data-mint")

    def test_guest_public_euro_finder(self):
        self.join()
        self.assertContains(self.guest.get(self.path), reverse("euro_finder"))
        self.assertNotContains(self.guest.get(reverse("euro_finder")), str(self.helper.public_id))

    def test_guest_gallery_sides(self):
        self.join()
        coin = self.issue.coin_type
        coin.obverse_image = "coins/face.jpg"
        coin.reverse_image = "coins/back.jpg"
        coin.save()
        page = self.guest.get(self.path)
        self.assertContains(page, 'data-face="Аверс"')
        self.assertContains(page, 'data-face="Реверс"')
        self.assertNotContains(page, 'data-face="Гурт"')
        coin.edge_image = "coins/rim.jpg"
        coin.save()
        page = self.guest.get(self.path)
        self.assertContains(page, 'data-face="Гурт"')
        self.assertContains(page, 'id="hg"', count=1)
        coin.obverse_image = coin.reverse_image = ""
        coin.catalog_photos = {"obverse_reverse": {"path": "coins/both.jpg"}}
        coin.save()
        page = self.guest.get(self.path)
        self.assertContains(page, 'data-face="Аверс и реверс"')
        self.assertContains(page, 'data-face="Гурт"')
        self.assertNotContains(page, 'data-face="Аверс"')
        self.assertNotContains(Client().get(self.path), "coins/both.jpg")

    def test_change_check_steps(self):
        self.join()
        query = {"mode": "check"}
        page = self.guest.get(self.path, query)
        self.assertEqual(page.context["country"], self.denom.currency_system.period.country)
        self.assertContains(page, "Выберите номинал")
        self.assertNotContains(page, "Польша")
        query["denom"] = self.denom.pk
        page = self.guest.get(self.path, query)
        self.assertEqual(page.context["years"], [("2020", 2020, 0), ("2018", 2018, 2)])
        query["year"] = 2020
        page = self.guest.get(self.path, query)
        self.assertContains(page, "Не требуется")
        self.assertNotContains(page, "data-issue=")
        self.assertNotContains(page, "личный сейф")
        query["year"] = 2018
        self.assertContains(self.guest.get(self.path, query), "Нужно ещё 1 шт.")
        self.assertEqual(self.quantity(0, 1).status_code, 200)
        self.assertContains(self.guest.get(self.path, query), "Уже отложено")
        self.assertEqual(self.quantity(1, 0).status_code, 200)
        self.helper.role = "observer"
        self.helper.save()
        self.assertNotContains(self.guest.get(self.path, query), "data-issue=")
        self.assertEqual(self.quantity(0, 1).status_code, 403)

    def test_change_check_scope(self):
        self.join()
        self.helper.denominations.add(self.other_denom)
        page = self.guest.get(self.path, {"mode":"check"})
        self.assertContains(page, "Выберите страну")
        query = dict(mode="check", country=self.other_denom.currency_system.period.country_id,
                     denom=self.denom.pk, year=2018)
        self.assertNotContains(self.guest.get(self.path, query), "Выпуск de")
        query["country"] = self.denom.currency_system.period.country_id
        other = CoinIssue.objects.create(coin_type=self.issue.coin_type, year=2018,
                                         title=self.issue.title, mint="A")
        page = self.guest.get(self.path, query)
        self.assertContains(page, "Не требуется")
        self.assertContains(page, "data-issue=", count=1)
        self.assertEqual(self.guest.post(self.path, dict(action="reserve", issue=other.pk)).status_code, 404)
        self.helper.regular = False
        self.helper.save()
        self.assertNotContains(self.guest.get(self.path, query), "Выпуск de")

    def test_photo_guide_owner_and_guest(self):
        import json
        self.join()
        coin = self.issue.coin_type
        coin.catalog_photos = {"obverse": {"path":"coins/germany/euro-2002-2026/km-257-obverse.jpg"}}
        coin.reverse_image = "coins/back.jpg"
        coin.save()
        url = reverse("coin_guide", args=[coin.pk])
        self.assertContains(self.client.get(reverse("coin_collection_wishes")), url)
        self.assertContains(self.guest.get(self.path), 'data-year="50,81"')
        self.assertContains(self.guest.get(self.path), 'data-mint="64,78"')
        self.assertEqual(self.guest.post(url, {"points":"{}"}).status_code, 302)
        page = self.client.get(url)
        path = page.context["photos"][1]["key"]
        for invalid in ([path, 120, 10], ["other", 50, 50], [path, None, 50]):
            self.assertEqual(self.client.post(url, {"points":json.dumps({"year":invalid})}).status_code, 400)
        self.client.post(url, {"points":json.dumps({"year":[path, 24.5, 65]})})
        self.assertContains(self.guest.get(self.path), 'data-year="24.5,65"')
        query = dict(mode="check", denom=self.denom.pk, year=2018)
        self.assertContains(self.guest.get(self.path, query), 'data-year="24.5,65"')
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, {"action":"reset"}).status_code, 404)
        coin.reverse_image = "coins/new.jpg"
        coin.save()
        self.assertNotContains(self.guest.get(self.path), 'data-year="24.5,65"')
        self.client.force_login(self.owner)
        self.client.post(url, {"action":"reset"})
        self.assertContains(self.guest.get(self.path), 'data-year="50,81"')

    def test_private_question(self):
        from io import BytesIO
        from uuid import uuid4
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        from apps.products.models import CoinQuestion
        self.join()
        key = uuid4()
        inbox = reverse("coin_questions")
        self.assertContains(self.guest.get(self.path), "Не уверен")
        self.assertContains(self.guest.get(self.path+"?mode=questions"), 'capture="environment"')
        def picture():
            stream = BytesIO()
            image = Image.new("RGB", (2000, 800), "gold")
            exif = Image.Exif()
            exif[270] = "private data"
            image.save(stream, "JPEG", exif=exif)
            return SimpleUploadedFile("a.jpg", stream.getvalue())
        for _ in range(2):
            result = self.guest.post(self.path, dict(action="ask", request_id=key, note="Германия",
                                                     obverse=picture(), edge=picture()))
            self.assertEqual(result.status_code, 302)
        item = CoinQuestion.objects.get()
        self.assertEqual(item.owner, self.owner)
        self.assertContains(self.client.get(inbox), "Германия")
        self.assertContains(self.client.get(reverse("coin_collection")), "На определение · 1")
        params = dict(photo=key, side="obverse", mode="questions")
        answer = self.guest.get(self.path, params)
        self.assertEqual(answer["Content-Type"], "image/jpeg")
        self.assertIn("no-store", answer["Cache-Control"])
        with Image.open(BytesIO(answer.content)) as im:
            self.assertFalse(im.getexif())
            self.assertEqual(im.width, 1800)
        self.assertEqual(self.client.get(inbox, params).content, answer.content)
        self.assertEqual(self.client.get(inbox, dict(photo=key, side="reverse")).status_code, 404)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(inbox, params).status_code, 404)
        self.assertEqual(self.client.post(inbox, dict(action="answer", item=key, status="keep")).status_code, 404)
        self.client.force_login(self.owner)
        self.client.post(inbox, dict(item=key, action="answer", status="keep", reply="2017 F"))
        self.assertContains(self.guest.get(self.path+"?mode=questions"), "2017 F")
        self.assertFalse(self.helper.reserved.exists())
        self.client.post(self.edit, dict(action="revoke"))
        self.assertNotEqual(self.guest.get(self.path, params)["Content-Type"], "image/jpeg")
        self.client.post(inbox, dict(action="delete", item=key, confirm="yes"))
        self.assertFalse(CoinQuestion.objects.exists())

    def test_question_invalid_and_observer(self):
        from uuid import uuid4
        from django.core.files.uploadedfile import SimpleUploadedFile
        from apps.products.models import CoinQuestion
        self.join()
        data = dict(action="ask", request_id=uuid4())
        self.assertContains(self.guest.post(self.path, data), "Добавьте хотя бы одно фото")
        self.assertContains(self.guest.post(self.path, dict(data, reverse=SimpleUploadedFile(
            "bad.jpg", b"wrong bytes"))), "исправную фотографию")
        self.helper.role = "observer"
        self.helper.save()
        self.assertNotContains(self.guest.get(self.path), "Не уверен")
        self.assertEqual(self.guest.post(self.path, data).status_code, 403)
        self.assertEqual(self.guest.get(self.path+"?mode=questions").status_code, 403)
        self.assertFalse(CoinQuestion.objects.exists())

    def test_collected_totals(self):
        self.join()
        url = self.path+"?mode=collected"
        self.assertContains(self.guest.get(url), "Пока ничего")
        cents, cent = self.catalog("Италия", "it", "20 евроцентов", 2019)
        CoinIssueWish.objects.create(owner=self.owner, issue=cent)
        self.helper.denominations.add(cents)
        for issue, qty in [(self.issue, 2), (cent, 3), (self.hidden, 4), (self.held, 9)]:
            HelperHold.objects.create(helper=self.helper, issue=issue, quantity=qty)
        other = CoinHelper.objects.create(owner=self.owner, name="Другой", role="helper")
        HelperHold.objects.create(helper=other, issue=self.issue, quantity=10)
        page = self.guest.get(url)
        self.assertContains(page, "2,60")
        self.assertEqual(page.context["collected"]["count"], 5)
        self.assertNotContains(page, "злотых")
        self.helper.denominations.add(self.other_denom)
        page = self.guest.get(url)
        self.assertContains(page, "8,00")
        self.assertEqual(page.context["collected"]["count"], 9)
        self.assertEqual(len(page.context["collected"]["currencies"]), 2)
        self.other_denom.name = "Без номинала"
        self.other_denom.save()
        self.assertContains(self.guest.get(url), "Без суммы · 4 шт.")
        self.helper.role = "observer"
        self.helper.save()
        self.assertEqual(self.guest.get(url).status_code, 403)
        self.assertNotContains(self.guest.get(self.path), "Что я собрал")

    def test_face_values(self):
        from apps.products.helper_totals import display, face
        for label, amount in [("50 грошей", "0,50"), ("1 000 лир", "1000,00"),
                              ("2½ шиллинга", "2,50"), ("10 копеек", "0,10"),
                              ("1,5 евро", "1,50"), ("1 пенни", "0,01")]:
            self.assertEqual(display(face(label, "example")), amount)
        self.assertEqual(display(face("1 шиллинг", "pre-decimal-pound-sterling")), "0,05")
        self.assertIsNone(face("10 жетонов", "unknown"))

    def test_trip_receive_and_replay(self):
        self.helper.denominations.add(self.other_denom)
        self.join()
        a = HelperHold.objects.create(helper=self.helper, issue=self.issue, quantity=5)
        b = HelperHold.objects.create(helper=self.helper, issue=self.hidden, quantity=3)
        HelperGoal.objects.create(owner=self.owner, issue=self.issue, quantity=5)
        url = self.path+"?mode=trip"
        report = reverse("coin_helper_report")
        data = dict(action="pack", version=self.guest.get(url).context["version"])
        for h in [a, b]:
            data.update({f"row_{h.pk}": "1", f"go_{h.pk}": "on", f"qty_{h.pk}": "2"})
        data[f"bag_{a.pk}"] = "on"
        self.assertContains(self.guest.post(url, data, follow=True), "Упаковано · 2")
        self.assertContains(self.guest.post(url, data), "Список изменился")
        page = self.client.get(report)
        self.assertContains(page, "привезёт 4 шт.")
        batch = dict(action="trip", batch=page.context["trips"][0]["batch"])
        b.trip = 1
        b.save(update_fields=["trip"])
        self.assertContains(self.client.post(report, batch, follow=True), "Список изменился")
        batch["batch"] = self.client.get(report).context["trips"][0]["batch"]
        for _ in range(2):
            self.client.post(report, batch)
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertEqual((a.quantity, a.trip, a.packed, b.quantity, b.trip), (3, 0, False, 3, 1))
        self.assertEqual(CoinSpecimen.objects.filter(issue=self.issue).count(), 2)
        self.assertEqual(HelperGoal.objects.get(issue=self.issue).quantity, 3)

    def test_trip_permissions_and_bounds(self):
        self.join()
        h = HelperHold.objects.create(helper=self.helper, issue=self.issue, quantity=2)
        url = self.path+"?mode=trip"
        data = dict(action="pack", version=self.guest.get(url).context["version"])
        data.update({f"row_{h.pk}": "1", f"go_{h.pk}": "on", f"qty_{h.pk}": "3"})
        self.assertContains(self.guest.post(url, data), "Нельзя взять больше")
        h.refresh_from_db()
        self.assertFalse(h.trip)
        self.helper.role = "observer"
        self.helper.save()
        self.assertEqual(self.guest.post(url, data).status_code, 403)
        self.assertEqual(self.guest.get(url).status_code, 403)

    def test_priority_bulk_scope_order_and_stale(self):
        self.helper.denominations.add(self.other_denom)
        self.join()
        url = reverse("coin_collection_wishes")
        goal = HelperGoal.objects.create(owner=self.owner, issue=self.hidden, quantity=0)
        data = dict(action="helper_goals", set_priority=1, priority=2,
                    batch=self.client.get(url).context["batch"], chosen=[self.issue.pk, self.hidden.pk])
        self.client.post(url, data)
        self.assertEqual(CoinIssueWish.objects.filter(priority=2).count(), 2)
        data.update(priority=3, chosen=[self.hidden.pk])
        self.client.post(url, data)
        self.assertEqual(CoinIssueWish.objects.filter(priority=2).count(), 2)
        data.update(batch=self.client.get(url).context["batch"])
        self.client.post(url, data)
        goal.refresh_from_db()
        self.assertEqual(goal.quantity, 0)
        self.assertEqual(self.guest.get(self.path).context["active"], self.other_denom)
        page = self.guest.get(self.path+"?priority=2")
        self.assertEqual(page.context["active"], self.denom)
        self.assertEqual(page.context["need_count"], 1)
        self.assertContains(page, "● Желательно найти")
        self.helper.denominations.remove(self.other_denom)
        self.assertEqual(self.guest.get(self.path+"?priority=3").context["need_count"], 0)

    def test_type_checklist_cell(self):
        pk = self.issue.pk
        url = reverse("coin_type", args=[self.issue.coin_type_id])
        HelperHold.objects.create(helper=self.helper, issue=self.issue, quantity=2)
        for path in [url, reverse("coin_collection")+"?mode=issues"]:
            page = self.client.get(path)
            self.assertTemplateUsed(page, "coins/_collection_cell.html")
            self.assertContains(page, "У помощника · Андрей × 2")
        def post(action, count=0):
            return self.client.post(url, dict(issue=pk, action=action, expected_count=count,
                                              response="collection_controls"))
        self.assertContains(post("unwish"), 'aria-pressed="false"')
        self.assertContains(post("wish"), 'aria-pressed="true"')
        self.assertFalse(CoinSpecimen.objects.filter(issue=self.issue).exists())
        self.assertContains(post("add"), "Добавить детали")
        self.assertContains(post("add"), "Есть · 1 экз.")
        response = post("add", 1)
        for label in ["Дубли", "Есть · 2 экз.", "К выпуску", "У помощника", "Подтвердить удаление"]:
            self.assertContains(response, label)
        self.assertNotContains(Client().get(url), "У помощника")
        self.assertEqual(post("unknown").status_code, 400)

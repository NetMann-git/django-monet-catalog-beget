from unittest.mock import patch
from django.test import TestCase
import test_coin_sync_api as base
from apps.products import coin_sync_catalog as cat
from apps.products.models import CoinIssue, HelperGoal, CoinIssueWish


class CatalogSyncTests(TestCase):
    setUp = base.SyncApiTests.setUp
    read = base.SyncApiTests.read
    step = base.SyncApiTests.step
    web_setup = base.SyncApiTests.web_setup
    sync = base.SyncApiTests.sync
    remote = base.SyncApiTests.remote
    post = base.SyncApiTests.post
    unified = base.SyncApiTests.unified
    helpers_setup = base.SyncApiTests.helpers_setup
    sync_helpers = base.SyncApiTests.sync_helpers

    def duplicate(self):
        return CoinIssue.objects.create(
            issuer="Россия", title="Рубль", denomination="1 рубль", year=1999
        )

    def test_issue_reason(self):
        snap = cat.issue_snapshot(self.issue)
        self.assertEqual(cat.inspect([snap], []), {})
        snap["variety"] = "иная"
        self.assertIn("Разновидность", str(cat.inspect([snap], [])))
        self.assertIn("Нет номинала", str(cat.inspect([], ["xx/yy/zz/1"])))

    def test_owner(self):
        r = self.post(self.key, action="catalog_check", username="other", issues=[], scopes=[])
        self.assertEqual(r.status_code, 409)

    def test_partial_and_resume(self):
        self.helpers_setup()
        self.sync_helpers(self.unified())
        duplicate = self.duplicate()
        self.hold.quantity = 14
        self.hold.save()
        good = CoinIssue.objects.create(issuer="Россия", title="Два", denomination="2 рубля", year=1999)
        HelperGoal.objects.create(owner=self.user, issue=good, quantity=6)
        plan = self.unified()
        self.assertContains(plan, "Дубли выпуска")
        self.assertContains(plan, "Отложено ·")
        self.assertEqual(plan.context["diagnosis"]["skipped"], 1)
        result = self.sync_helpers(plan)
        self.assertNotIn("X-Last-Sync", result)
        self.assertEqual(self.site[2][0]["quantity"], 3)
        self.assertIn(6, [r["quantity"] for r in self.site[3]])
        self.hold.refresh_from_db()
        self.assertEqual(self.hold.quantity, 14)
        duplicate.delete()
        self.assertIn("X-Last-Sync", self.sync_helpers(self.unified()))
        self.assertEqual(self.site[2][0]["quantity"], 14)

    def test_new_bundle(self):
        self.helpers_setup()
        self.duplicate()
        plan = self.unified()
        self.assertEqual(plan.context["diagnosis"]["skipped"], 2)
        self.assertNotContains(plan, 'name="helper0"')
        result = self.unified(plan, helper0="local", helper1="local")
        self.assertEqual(result.context["stage"], "verify")
        self.assertNotIn("X-Last-Sync", self.unified(result))
        self.assertFalse(any(self.site))

    def test_missing_server_scope(self):
        self.helpers_setup()
        with patch.object(cat, "inspect", side_effect=[{}, {"ru/coin-1/rub/one": "Нет номинала"}]):
            plan = self.unified()
        self.assertContains(plan, "Beget · Номинал")
        self.assertEqual(plan.context["diagnosis"]["skipped"], 1)
        self.sync_helpers(plan)
        self.assertFalse(self.site[0])
        self.assertFalse(self.site[2])
        self.assertEqual(len(self.site[3]), 1)

    def test_wish_and_incoming(self):
        self.helpers_setup()
        self.duplicate()
        CoinIssueWish.objects.create(owner=self.user, issue=self.issue)
        plan = self.web.post(self.url, dict(device=self.key, stage="preview", mode="all"))
        self.assertTrue(plan.context["wishlist"]["rows"][0]["blocked"])
        self.assertContains(plan, "Дубли выпуска")

    def test_incoming(self):
        self.duplicate()
        row = dict(uuid="uid", choices=[dict(key="uid/restore")])
        pair = dict(
            local=dict(specimens=[dict(sync_uuid="uid", issue=cat.issue_snapshot(self.issue))]),
            server=dict(specimens=[]),
        )
        helpers = dict(snapshots={k: dict(values={}, issues={}) for k in pair}, rows=[])
        wishlist = dict(rows=[], pair={k: {} for k in pair}, counts=dict(blocked=0))
        result = cat.compare(
            lambda *a, **kw: dict(problems=cat.inspect(**kw)), helpers, wishlist, dict(rows=[row]), pair
        )
        self.assertEqual(result["skipped"], 1)
        self.assertTrue(row["defer"])
        self.assertEqual(row["choices"], [])

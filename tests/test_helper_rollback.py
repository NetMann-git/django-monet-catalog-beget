import json
import os
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import TestCase

from apps.products import coin_sync_helpers as helpers
from apps.products.models import CoinHelper, CoinIssue, CoinIssueWish, HelperGoal, HelperHold


class OfflineRollbackTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.user = get_user_model().objects.create_user(username="owner")
        self.issue = CoinIssue.objects.create(issuer="Тест", denomination="1 рубль", year=2020, title="Монета")
        self.person = CoinHelper.objects.create(owner=self.user, name="Олег", role="helper")
        self.wish = CoinIssueWish.objects.create(owner=self.user, issue=self.issue, priority=3)
        self.goal = HelperGoal.objects.create(owner=self.user, issue=self.issue, quantity=5)
        self.hold = HelperHold.objects.create(helper=self.person, issue=self.issue, quantity=3, trip=2, packed=True)
        self.save("baseline.json")
        self.save("helpers318.json", common=helpers.index(self.user)["values"])
        self.save("last-complete.json", time="22.12.2026 11:09")

    def save(self, name, **values):
        values.setdefault("users", dict(local="owner", server="remote"))
        (self.home/name).write_text(json.dumps(values), encoding="utf-8")

    def preview(self):
        out = StringIO()
        with self.settings(MOONETA_SYNC_CLIENT_DIR=self.home), patch("socket.socket.connect", side_effect=AssertionError):
            call_command("rollback_coin_helpers", username="owner", stdout=out)
        return out.getvalue()

    def test_removed_issue_and_trip(self):
        self.hold.delete()
        self.goal.delete()
        preview = self.preview()
        self.assertIn("Изменений · 2", preview)
        self.assertIn("упаковано", preview)
        self.assertFalse(HelperGoal.objects.exists())
        self.assertFalse(HelperHold.objects.exists())
        self.assertEqual(CoinIssueWish.objects.get().priority, 3)
        self.assertFalse((self.home/"backups").exists())

    def test_missing_and_foreign(self):
        (self.home/"helpers318.json").unlink()
        with self.assertRaises(CommandError):
            self.preview()
        self.save("helpers318.json", users=dict(local="another", server="remote"), common={})
        with self.assertRaisesRegex(CommandError, "владельцы"):
            self.preview()

    def test_partial_and_pending(self):
        os.utime(self.home/"last-complete.json", (100, 100))
        with self.assertRaisesRegex(CommandError, "частичная"):
            self.preview()
        self.save("pending.json")
        with self.assertRaisesRegex(CommandError, "незавершённая"):
            self.preview()

    def test_bundled_change(self):
        self.person.delete()
        self.assertIn("Изменений · 1. Строк · 2", self.preview())

import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile

from django.contrib.auth import get_user_model
from django.core.management import call_command, CommandError
from django.test import TestCase

from apps.products.coin_backup import read_archive
from apps.products.models import CoinIssue, CoinSpecimen
from apps.products.models.coin import CoinImportReceipt
from apps.products.management.commands.prepare_coin_uuids import digest


class RegularTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.user = get_user_model().objects.create_user(username="admin")
        issue = CoinIssue.objects.create(issuer="Россия", denomination="Рубль", year=1999, title="Рубль")
        self.coin = CoinSpecimen.objects.create(owner=self.user, issue=issue, notes="ПК", condition="XF")
        path = self.root / "source"
        call_command("export_coin_collection", username="admin", output=path)
        self.snaps = {}
        for key in ("base_local", "base_server", "local", "server"):
            snap = json.loads(path.read_text(encoding="utf-8"))
            snap["snapshot_id"] = str(uuid4())
            if key.startswith("base"):
                snap["specimens"][0]["values"]["notes"] = "раньше"
            self.snaps[key] = snap
        self.remote = self.snaps["server"]["specimens"][0]
        self.remote["values"].update(notes="сервер", storage_location="Альбом")
        self.files = {k:self.root/k for k in self.snaps}
        self.pkg = self.root / "packages"
        self.zip = self.root / "before.zip"

    def review(self):
        for key, path in self.files.items():
            path.write_text(json.dumps(self.snaps[key]))
        call_command("compare_coin_changes", **self.files, output=self.root/"report")
        return json.loads((self.root/"report/changes.json").read_text(encoding="utf-8"))

    def prepare(self, report, source="server"):
        choices = {c["key"]:source for r in report["rows"] for c in r["choices"]}
        path = self.root / "choices.json"
        path.write_text(json.dumps(dict(format="mooneta-sync-choices-v1", review_id=report["review_id"],
                                        choices=choices)))
        call_command("prepare_coin_sync", **self.files, output=self.pkg, local_user="admin", server_user="admin",
                     decisions=path if choices else None)

    def apply(self, side="local", **extra):
        path = self.pkg / (side+".json")
        opts = dict(side=side, username="admin", package=path, apply=True, backup_before=self.zip,
                    confirm=digest(json.loads(path.read_text(encoding="utf-8"))))
        opts.update(extra)
        call_command("apply_coin_sync", **opts)

    def test_conflict(self):
        report = self.review()
        self.assertIn("Скачать решения", (self.root/"report/review.html").read_text(encoding="utf-8"))
        self.prepare(report)
        self.apply(apply=False)
        self.assertFalse(self.zip.exists())
        self.apply()
        self.apply()
        self.coin.refresh_from_db()
        self.assertEqual((self.coin.notes, self.coin.storage_location), ("сервер", "Альбом"))
        with ZipFile(self.zip) as archive:
            self.assertEqual(read_archive(archive, self.user)["specimens"][0]["notes"], "ПК")
        self.assertEqual(CoinImportReceipt.objects.count(), 1)

    def test_auto_both(self):
        self.remote["values"]["notes"] = "раньше"
        self.prepare(self.review())
        self.apply()
        self.coin.refresh_from_db()
        self.assertEqual(self.coin.storage_location, "Альбом")
        CoinSpecimen.objects.filter(pk=self.coin.pk).update(**self.remote["values"])
        self.apply("server", backup_before=self.root/"server.zip")
        self.coin.refresh_from_db()
        self.assertEqual((self.coin.notes, self.coin.storage_location), ("ПК", "Альбом"))

    def test_add_and_rollback(self):
        self.snaps["server"]["specimens"].append(dict(deepcopy(self.remote), id=2, sync_uuid=str(uuid4())))
        self.prepare(self.review())
        original = CoinSpecimen.save_base
        def fail(obj, *args, **kwargs):
            if kwargs.get("raw"):
                raise ValueError("сбой")
            return original(obj, *args, **kwargs)
        with patch.object(CoinSpecimen, "save_base", fail), self.assertRaises(CommandError):
            self.apply()
        self.coin.refresh_from_db()
        self.assertEqual(self.coin.notes, "ПК")
        self.assertFalse(CoinImportReceipt.objects.exists())
        self.apply(backup_before=self.root/"retry.zip")
        self.assertEqual(CoinSpecimen.objects.count(), 2)

    def test_stale(self):
        report = self.review()
        with self.assertRaises(CommandError):
            self.prepare(dict(report, review_id="bad"))
        self.prepare(report)
        with self.assertRaises(CommandError):
            self.apply(confirm="bad")
        CoinSpecimen.objects.update(notes="новая правка")
        with self.assertRaises(CommandError):
            self.apply()
        self.assertFalse(self.zip.exists())

    def test_skip(self):
        self.prepare(self.review(), "skip")
        self.apply()
        self.assertFalse(self.zip.exists())

    def test_restore(self):
        self.snaps["local"]["specimens"] = []
        self.coin.delete()
        self.prepare(self.review(), "restore")
        self.apply()
        self.assertEqual(CoinSpecimen.objects.get().notes, "сервер")

    def test_money(self):
        for side in ("base_local", "base_server"):
            self.snaps[side]["specimens"][0]["values"].update(purchase_price="12.00", purchase_currency="RUB")
        self.snaps["local"]["specimens"][0]["values"].update(purchase_price="15.00", purchase_currency="RUB")
        self.remote["values"].update(notes="ПК", purchase_price="12.00", purchase_currency="EUR")
        report = self.review()
        self.assertEqual(report["choice_count"], 1)
        self.prepare(report)
        target = json.loads((self.pkg/"local.json").read_text(encoding="utf-8"))["updates"][self.remote["sync_uuid"]]
        self.assertEqual((target["purchase_price"], target["purchase_currency"]), ("12.00", "EUR"))

    def test_photo_deferred(self):
        self.remote["photos"] = ["edge"]
        report = self.review()
        self.assertTrue(report["rows"][0]["defer"])
        self.prepare(report)
        self.apply()
        self.assertFalse(self.zip.exists())

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import TestCase

from apps.products.coin_backup import read_archive
from apps.products.management.commands.prepare_coin_uuids import digest
from apps.products.models import CoinIssue, CoinSpecimen
from apps.products.models.coin import CoinImportReceipt


class ImportTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.user = get_user_model().objects.create_user(username="admin")
        self.issue = CoinIssue.objects.create(issuer="Россия", denomination="Рубль", year=1999, title="Рубль")
        self.files = dict(local=self.root/"local", server=self.root/"server", server_catalog=self.root/"catalog")
        self.packages = self.root/"packages"
        self.backup = self.root/"before.zip"
        self.rows = {}
        # Simulate two independent installations, never reusing the source PK for insertion.
        for side, n in (("local", 16), ("server", 1)):
            CoinSpecimen.objects.all().delete()
            self.rows[side] = [CoinSpecimen.objects.create(owner=self.user, issue=self.issue, condition="XF",
                                notes=f"{side} №{i}", purchase_price="12.50", purchase_currency="EUR",
                                storage_location="Альбом") for i in range(n)]
            call_command("export_coin_collection", username="admin", output=self.files[side])
        call_command("export_sync_catalog", output=self.files["server_catalog"])
        call_command("preview_coin_sync", **self.files, output=self.root/"plan")
        call_command("prepare_coin_import", **self.files, plan=self.root/"plan/sync.json",
                     local_user="admin", server_user="admin", output=self.packages)

    def run_import(self, side="server", apply=True, **extra):
        path = self.packages/(side+".json")
        opts = dict(side=side, username="admin", package=path, apply=apply, backup_before=self.backup,
                    confirm=digest(json.loads(path.read_text(encoding="utf-8"))))
        opts.update(extra)
        call_command("import_coin_collection", **opts)

    def test_server(self):
        self.run_import(apply=False)
        self.assertFalse(self.backup.exists())
        self.run_import()
        with ZipFile(self.backup) as z:
            self.assertEqual(len(read_archive(z, self.user)["specimens"]), 1)
        self.assertEqual(CoinSpecimen.objects.count(), 17)
        self.run_import()
        self.assertEqual(CoinSpecimen.objects.count(), 17)
        obj = CoinSpecimen.objects.get(sync_uuid=self.rows["local"][0].sync_uuid)
        self.assertEqual(obj.notes, "local №0")
        obj.delete()
        self.run_import()
        self.assertEqual(CoinSpecimen.objects.count(), 16)
        self.assertEqual(CoinImportReceipt.objects.count(), 1)

    def test_local(self):
        CoinSpecimen.objects.all().delete()
        for row in self.rows["local"]:
            row.save_base(raw=True, force_insert=True)
        self.run_import("local")
        self.assertEqual(CoinSpecimen.objects.count(), 17)
        self.assertEqual(CoinSpecimen.objects.get(sync_uuid=self.rows["server"][0].sync_uuid).notes, "server №0")

    def test_invalid(self):
        for opts in (dict(confirm="wrong"), dict(username="other"), dict(backup_before=None)):
            with self.assertRaises(CommandError):
                self.run_import(**opts)
        CoinSpecimen.objects.update(notes="Изменено")
        with self.assertRaises(CommandError):
            self.run_import()
        self.assertFalse(self.backup.exists())

    def test_rollback(self):
        original = CoinSpecimen.save_base
        def fail(obj, **kw):
            if obj.notes == "local №5":
                raise ValueError("сбой")
            original(obj, **kw)
        with patch.object(CoinSpecimen, "save_base", fail), self.assertRaises(CommandError):
            self.run_import()
        self.assertEqual(CoinSpecimen.objects.count(), 1)
        self.assertFalse(CoinImportReceipt.objects.exists())
        with self.assertRaises(CommandError):
            self.run_import()
        self.assertEqual(CoinSpecimen.objects.count(), 1)

    def test_ambiguous(self):
        self.issue.pk = None
        self.issue.save()
        with self.assertRaises(CommandError):
            self.run_import()
        self.assertFalse(self.backup.exists())

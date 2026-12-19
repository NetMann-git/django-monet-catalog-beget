import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

from django.contrib.auth import get_user_model
from django.core.management import call_command, CommandError
from django.test import TestCase

from apps.products.management.commands.prepare_coin_uuids import digest
from apps.products.models import CoinIssue, CoinSpecimen


class IdentityTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.user = get_user_model().objects.create_user(username="owner")
        self.issue = CoinIssue.objects.create(title="Рубль", year=1999)
        self.coin = CoinSpecimen.objects.create(owner=self.user, issue=self.issue, sync_uuid=None)
        self.extra = CoinSpecimen.objects.create(owner=self.user, issue=self.issue, sync_uuid=None)
        self.inputs = {name: self.root / name for name in ("local", "server", "decisions")}
        call_command("export_coin_collection", username="owner", output=self.inputs["local"])
        self.local = json.loads(self.inputs["local"].read_text(encoding="utf-8"))
        self.local["specimens"][0].pop("sync_uuid")
        self.inputs["local"].write_text(json.dumps(self.local))
        self.server = dict(self.local, snapshot_id=str(uuid4()), specimens=[dict(self.local["specimens"][0], id=88)])
        self.inputs["server"].write_text(json.dumps(self.server))
        self.decisions = dict(format="mooneta-reconciliation-pairs-v1", local_snapshot=self.local["snapshot_id"],
                              server_snapshot=self.server["snapshot_id"], pairs=[dict(local_id=self.coin.pk, server_id=88)])
        self.inputs["decisions"].write_text(json.dumps(self.decisions))
        self.plan = self.root / "plan"
        self.maps = self.root / "maps"
        call_command("preview_coin_merge", **self.inputs, output=self.plan)
        self.prepare()
        self.mapping = self.maps / "local.json"
        self.data = json.loads(self.mapping.read_text())
        self.before = self.root / "backup.zip"

    def prepare(self):
        call_command("prepare_coin_uuids", **self.inputs, plan=self.plan / "plan.json", output=self.maps)

    def assign(self, apply=True, side="local"):
        call_command("assign_coin_uuids", mapping=self.mapping, username="owner", side=side,
                     apply=apply, backup_before=self.before, confirm=digest(self.data))

    def test_roundtrip(self):
        self.assign(False)
        self.assertFalse(self.before.exists())
        self.assertFalse(CoinSpecimen.objects.filter(sync_uuid__isnull=False).exists())
        self.assign()
        self.assign()
        coin = CoinSpecimen.objects.get(pk=self.coin.pk)
        self.assertEqual(coin.updated_at, self.coin.updated_at)
        target = UUID(json.loads((self.maps / "server.json").read_text())["rows"][0]["uuid"])
        self.assertEqual(coin.sync_uuid, target)
        self.assertNotEqual(CoinSpecimen.objects.get(pk=self.extra.pk).sync_uuid, target)
        call_command("restore_coin_collection", username="owner", archive=self.before,
                     apply=True, backup_before=self.root / "undo.zip")
        self.assertEqual(CoinSpecimen.objects.get(pk=self.coin.pk).sync_uuid, target)
        self.assertEqual(CoinSpecimen.objects.create(owner=self.user, issue=self.issue).sync_uuid.version, 4)
        self.assertTrue(self.before.exists())

    def test_stale_and_wrong_side(self):
        with self.assertRaises(CommandError):
            self.assign(side="server")
        CoinSpecimen.objects.filter(pk=self.extra.pk).update(notes="Изменено")
        with self.assertRaises(CommandError):
            self.assign()
        self.assertFalse(self.before.exists())
        self.assertFalse(CoinSpecimen.objects.filter(sync_uuid__isnull=False).exists())

    def test_duplicate_and_reassignment(self):
        self.assign()
        original = self.data["rows"][0]["uuid"]
        for uid in (self.data["rows"][1]["uuid"], str(uuid4())):
            self.data["rows"][0]["uuid"] = uid
            self.mapping.write_text(json.dumps(self.data))
            with self.assertRaises(CommandError):
                self.assign(False)
        self.assertEqual(str(CoinSpecimen.objects.get(pk=self.coin.pk).sync_uuid), original)

    def test_unreviewed(self):
        self.decisions["pairs"] = []
        self.inputs["decisions"].write_text(json.dumps(self.decisions))
        self.plan = self.root / "new-plan"
        self.maps = self.root / "new-maps"
        call_command("preview_coin_merge", **self.inputs, output=self.plan)
        with self.assertRaises(CommandError):
            self.prepare()
        self.assertFalse(self.maps.exists())

    def test_server(self):
        CoinSpecimen.objects.filter(pk=self.extra.pk).delete()
        CoinSpecimen.objects.filter(pk=self.coin.pk).update(id=88)
        self.mapping = self.maps / "server.json"
        self.data = json.loads(self.mapping.read_text())
        self.assign(side="server")
        self.assertEqual(str(CoinSpecimen.objects.get(pk=88).sync_uuid), self.data["rows"][0]["uuid"])

    def test_stale_form_and_legacy_archive(self):
        from zipfile import ZipFile
        from django.core import signing
        from apps.products.coin_backup import SALT, snapshot
        data = snapshot(self.user)
        for row in data["specimens"]:
            del row["sync_uuid"]
        legacy = self.root / "legacy.zip"
        with ZipFile(legacy, "w") as archive:
            archive.writestr("collection.signed", signing.dumps(data, salt=SALT, compress=True))
        self.assign()
        self.coin.notes = "Из формы до назначения"
        self.coin.save()
        target = UUID(self.data["rows"][0]["uuid"])
        self.assertEqual(CoinSpecimen.objects.get(pk=self.coin.pk).sync_uuid, target)
        call_command("restore_coin_collection", username="owner", archive=legacy, apply=True,
                     backup_before=self.root / "before-legacy.zip")
        self.coin.refresh_from_db()
        self.assertEqual(self.coin.sync_uuid, target)
        self.assertEqual(self.coin.notes, "")

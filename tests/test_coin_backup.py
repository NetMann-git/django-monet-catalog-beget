from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import ZipFile

from django.contrib.auth import get_user_model
from django.core.management import call_command, CommandError
from django.test import TestCase

from apps.products.coin_backup import snapshot
from apps.products.models import (
    CoinCollectionPreset, CoinIssue, CoinIssueWish, CoinSpecimen,
    CoinSpecimenExchange, CoinSpecimenPhoto,
)


class BackupTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.archive = Path(tmp.name) / "collection.zip"
        self.before = Path(tmp.name) / "before.zip"
        self.user = get_user_model().objects.create_user(username="collector")
        self.other = get_user_model().objects.create_user(username="another")
        self.issue = CoinIssue.objects.create(title="Рубль", year=1999)
        self.first = CoinSpecimen.objects.create(owner=self.user, issue=self.issue, notes="Монета",
                                                purchase_request_id=uuid4(), exchanged_on=date(2020, 1, 1))
        second = CoinSpecimen.objects.create(owner=self.user, issue=self.issue, sold_on=date(2021, 1, 1),
                                             sale_price="123.40", sale_currency="RUB")
        CoinSpecimenExchange.objects.create(owner=self.user, given=self.first, received=second)
        CoinSpecimenPhoto.objects.create(specimen=second, side="edge", image=b"\xff\x00", content_type="image/jpeg")
        CoinIssueWish.objects.create(owner=self.user, issue=self.issue)
        CoinCollectionPreset.objects.create(owner=self.user, name="Подборка", target="coin_collection")
        CoinSpecimen.objects.create(owner=self.other, issue=self.issue)
        self.initial = snapshot(self.user)
        self.untouched = snapshot(self.other)
        self.backup()

    def test_pre_priority_archive(self):
        from apps.products.coin_backup import validate
        row = self.initial["wishes"][0]
        del row["priority"]
        validate(self.initial, self.user)
        self.assertEqual(row["priority"], 0)

    def backup(self):
        call_command("backup_coin_collection", username="collector", output=self.archive)

    def restore(self, **kw):
        call_command("restore_coin_collection", username="collector", archive=self.archive, **kw)

    def test_roundtrip(self):
        CoinSpecimenExchange.objects.filter(owner=self.user).delete()
        CoinSpecimen.objects.filter(owner=self.user).exclude(pk=self.first.pk).delete()
        CoinSpecimen.objects.filter(owner=self.user).update(notes="После сверки")
        CoinSpecimen.objects.create(owner=self.user, issue=self.issue)
        CoinIssueWish.objects.filter(owner=self.user).delete()
        CoinCollectionPreset.objects.filter(owner=self.user).delete()
        changed = snapshot(self.user)
        self.restore()
        self.assertEqual(snapshot(self.user), changed)
        self.restore(apply=True, backup_before=self.before)
        self.assertEqual(snapshot(self.user), self.initial)
        self.assertEqual(snapshot(self.other), self.untouched)
        self.archive = self.before
        self.restore(apply=True, backup_before=self.before.with_name("again.zip"))
        self.assertEqual(snapshot(self.user), changed)

    def test_safeguards(self):
        with self.assertRaises(CommandError):
            self.backup()
        with self.assertRaises(CommandError):
            self.restore(apply=True)
        with self.assertRaises(CommandError):
            self.restore(apply=True, backup_before=self.archive)
        with self.assertRaises(CommandError):
            call_command("restore_coin_collection", username="another", archive=self.archive)
        with self.settings(SECRET_KEY="different-installation"):
            with self.assertRaises(CommandError):
                self.restore()
        self.issue.year = 2000
        self.issue.save()
        with self.assertRaises(CommandError):
            self.restore()

    def test_corruption(self):
        with ZipFile(self.archive) as source, ZipFile(self.before, "w") as target:
            for name in source.namelist():
                target.writestr(name, b"wrong" if name.startswith("photos/") else source.read(name))
        self.archive = self.before
        with self.assertRaises(CommandError):
            self.restore()
        self.assertEqual(snapshot(self.user), self.initial)

    def test_rollback(self):
        from unittest.mock import patch
        CoinSpecimen.objects.filter(owner=self.user).update(notes="Новое")
        current = snapshot(self.user)
        with patch.object(CoinSpecimenPhoto, "save_base", side_effect=ValueError):
            with self.assertRaises(CommandError):
                self.restore(apply=True, backup_before=self.before)
        self.assertEqual(snapshot(self.user), current)

    def test_listing(self):
        from apps.products.models import Product
        listing = Product.objects.create(source_specimen=self.first, title="Монета", slug="coin", price=100)
        with self.assertRaises(CommandError):
            self.restore(apply=True, backup_before=self.before)
        self.archive = self.archive.with_name("listed.zip")
        self.backup()
        CoinSpecimen.objects.filter(pk=self.first.pk).update(notes="Изменено")
        self.restore(apply=True, backup_before=self.before)
        listing.refresh_from_db()
        self.assertEqual(listing.source_specimen_id, self.first.pk)
        self.assertEqual(listing.source_specimen.notes, "Монета")

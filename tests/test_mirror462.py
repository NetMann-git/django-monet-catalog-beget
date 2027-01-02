import json
from django.test import TestCase, override_settings
from django.core.management import CommandError
import test_coin_sync_api as base
from apps.products import coin_mirror as m


class MirrorTests(TestCase):
    setUp = base.SyncApiTests.setUp
    read = base.SyncApiTests.read
    step = base.SyncApiTests.step
    web_setup = base.SyncApiTests.web_setup
    sync = base.SyncApiTests.sync
    remote = base.SyncApiTests.remote
    post = base.SyncApiTests.post
    unified = base.SyncApiTests.unified
    picture = base.SyncApiTests.picture

    def direction(self, side):
        self.web_setup()
        self.server["notes"] = "на сайте"
        review = self.step("mirror_" + side)
        self.assertContains(review, "mirror_ok")
        self.assertEqual(self.read()["notes"], "до")
        result = self.step("mirror_apply", token=review.context["token"], mirror_ok="1")
        self.assertIn("X-Last-Sync", result)
        expected = "до" if side == "local" else "на сайте"
        self.assertEqual(self.read()["notes"], expected)
        self.assertEqual(self.server["notes"], expected)
        self.assertEqual(len(list(self.root.rglob("before-mirror-*.zip"))), 1)

    def test_from_pc(self):
        self.direction("local")

    def test_from_site(self):
        self.direction("server")

    @override_settings(DATA_UPLOAD_MAX_NUMBER_FIELDS=10)
    def test_compact(self):
        self.web_setup()
        self.server["notes"] = "на сайте"
        self.coin.notes = "дом"
        self.coin.save()
        review = self.unified()
        fields = {f"photo{i}": "skip" for i in range(10010)}
        fields[str(self.coin.sync_uuid) + "/notes"] = "server"
        result = self.unified(review, decisions=json.dumps(fields))
        for _ in range(4):
            if "X-Last-Sync" in result:
                break
            result = self.unified(result)
        self.assertEqual(self.read()["notes"], "на сайте")
        self.assertIn("X-Last-Sync", result)

    def test_expired_source_and_no_confirmation(self):
        self.web_setup()
        self.server["notes"] = "новое"
        review = self.step("mirror_server")
        data = dict(device=self.key, stage="mirror_apply", token=review.context["token"])
        self.assertContains(self.web.post(self.url, data), 'role="alert"')
        self.server["notes"] = "другой вариант"
        self.assertContains(self.web.post(self.url, dict(data, mirror_ok="1")), 'role="alert"')
        self.assertEqual(self.read()["notes"], "до")

    def test_delete_add_and_restore_photo(self):
        empty = m.state(self.user)
        other = m.CoinSpecimen.objects.create(owner=self.user, issue=self.issue, notes="дубль")
        raw = self.picture("red")
        other.photos.create(side="edge", image=raw, content_type="image/png")
        m.CoinIssueWish.objects.create(owner=self.user, issue=self.issue)
        m.helpers.HelperGoal.objects.create(owner=self.user, issue=self.issue, quantity=4)
        full = m.state(self.user)
        m.replace(self.user, self.home, m.digest(full), empty, None)
        self.assertEqual(m.state(self.user), empty)

        def call(action, **kw):
            return m.api(
                self.user, self.home, dict(action="mirror_" + action, username="admin", **kw), "local"
            )

        ticket = call("check", before=m.digest(empty), new=full)["ticket"]
        with self.assertRaises(CommandError):
            call("commit", ticket=ticket, new=full)
        self.assertEqual(m.state(self.user), empty)
        call("part", ticket=ticket, number=0, chunk=m.images.encode(raw), code=m.images.sha(raw))
        call("commit", ticket=ticket, new=full)
        self.assertEqual(m.state(self.user), full)
        self.assertEqual(self.read()["notes"], "до")
        with self.assertRaises(CommandError):
            call("commit", ticket=ticket, new=full)

    def test_limit_reproduction(self):
        self.web_setup()
        with self.settings(DATA_UPLOAD_MAX_NUMBER_FIELDS=10000):
            self.web.handler.enforce_csrf_checks = True
            self.web.cookies["csrftoken"] = "a" * 32
            with self.assertLogs("django.security.TooManyFieldsSent", level="ERROR"):
                reply = self.web.post(
                    self.url,
                    dict(
                        stage="confirm",
                        csrfmiddlewaretoken="a" * 32,
                        **{f"photo{i}": "skip" for i in range(10010)},
                    ),
                )
            self.assertEqual(reply.status_code, 400)

    def test_target_changed(self):
        self.web_setup()
        self.server["notes"] = "прежнее"
        review = self.step("mirror_local")
        self.server["notes"] = "после просмотра"
        result = self.web.post(
            self.url,
            dict(stage="mirror_apply", device=self.key, token=review.context["token"], mirror_ok="1"),
        )
        self.assertContains(result, 'role="alert"')
        self.assertEqual(self.server["notes"], "после просмотра")
        self.assertFalse(list(self.root.rglob("before-mirror-*.zip")))

    def test_backup_failure(self):
        from unittest.mock import patch

        empty = m.state(self.user)
        m.CoinSpecimen.objects.create(owner=self.user, issue=self.issue)
        before = m.state(self.user)
        with patch.object(m, "write_archive", side_effect=OSError), self.assertRaises(OSError):
            m.replace(self.user, self.home, m.digest(before), empty, None)
        self.assertEqual(m.state(self.user), before)

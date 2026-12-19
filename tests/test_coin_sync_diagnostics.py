import json
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TestCase

from apps.products.coin_sync_diagnostics import challenge

CLI = "apps.products.management.commands.diagnose_coin_sync.remote"


class DiagnosticTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.client = Client(enforce_csrf_checks=True)
        self.user = get_user_model().objects.create_user(username="hidden-user")
        self.device = dict(user=self.user.pk, username=self.user.username, hash="a"*64)
        self.file = self.root / "device.json"
        self.file.write_text(json.dumps(self.device))
        self.probe = "1"*64
        self.ticket = challenge(self.root, self.device, self.probe)

    def send(self, token=None, action="diagnose", ticket=None, secure=True):
        headers = {} if token is None else {"HTTP_X_MOONETA_KEY": token}
        reply = self.client.post("/api/v1/collection/sync/", content_type="application/json",
                                 data=json.dumps(dict(action=action, challenge=ticket or self.ticket)),
                                 secure=secure, **headers)
        for private in (self.probe, self.device["hash"], str(self.root), self.user.username, self.ticket):
            self.assertNotIn(private, reply.content.decode())
        return reply

    def test_header(self):
        with self.settings(MOONETA_SYNC_HOME=self.root):
            for token, state in ((None, "missing"), ("2"*64, "changed"), (self.probe, "ok")):
                with self.assertNumQueries(1) as sql:
                    result = self.send(token).json()["diagnostic"]
                self.assertTrue(sql[0]["sql"].startswith("SELECT"))
                self.assertEqual(result, dict(header=state, path="ok", file="ok", user="ok", device="ok"))

    def test_private(self):
        with self.settings(MOONETA_SYNC_HOME=self.root):
            self.assertEqual(self.send(self.probe, secure=False).status_code, 400)
            for action in ("apply", "check", "snapshot"):
                self.assertEqual(self.send(self.probe, action=action).status_code, 403)
            self.assertEqual(self.send(ticket="invalid").status_code, 403)
            with patch("django.core.signing.time.time", return_value=1):
                old = challenge(self.root, self.device, self.probe)
            self.assertEqual(self.send(ticket=old).status_code, 403)

    def test_file(self):
        with self.settings(MOONETA_SYNC_HOME=self.root/"other"):
            result = self.send(self.probe).json()["diagnostic"]
            self.assertEqual((result["path"], result["file"]), ("different", "missing"))
        with self.settings(MOONETA_SYNC_HOME=self.root):
            self.file.write_text("bad")
            self.assertEqual(self.send().json()["diagnostic"]["file"], "invalid")
            self.file.write_text(json.dumps(dict(self.device, hash="b"*64)))
            self.assertEqual(self.send().json()["diagnostic"]["device"], "different")
            self.user.is_active = False
            self.user.save()
            self.assertEqual(self.send().json()["diagnostic"]["user"], "inactive")

    def test_command(self):
        def transport(token, **data):
            self.assertEqual(data["action"], "diagnose")
            self.assertNotIn(self.device["hash"], json.dumps(data))
            return self.send(token, ticket=data["challenge"]).json()
        out = StringIO()
        with self.settings(MOONETA_SYNC_HOME=self.root), patch(CLI, side_effect=transport):
            call_command("diagnose_coin_sync", stdout=out)
        self.assertIn("header=ok path=ok file=ok device=ok user=ok", out.getvalue())
        self.assertNotIn(self.user.username, out.getvalue())

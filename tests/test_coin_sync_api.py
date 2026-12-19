import json
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command, CommandError
from django.test import TestCase, Client

from apps.products.models import CoinIssue, CoinSpecimen
from apps.products.models.coin import CoinImportReceipt

CLI = "apps.products.management.commands.sync_coin_collection"


class SyncApiTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "pc"
        self.settings_ctx = self.settings(MOONETA_SYNC_HOME=self.root/"server")
        self.settings_ctx.enable()
        self.addCleanup(self.settings_ctx.disable)
        self.client = Client(enforce_csrf_checks=True)
        self.user = get_user_model().objects.create_user(username="admin")
        self.issue = CoinIssue.objects.create(issuer="Россия", title="Рубль", denomination="1 рубль", year=1999)
        self.coin = CoinSpecimen.objects.create(owner=self.user, issue=self.issue, notes="до")
        self.server = self.read()
        out = StringIO()
        call_command("coin_sync_key", username="admin", stdout=out)
        self.key = out.getvalue().strip().splitlines()[-1]

    def read(self):
        return CoinSpecimen.objects.values().get(pk=self.coin.pk)

    def post(self, key, secure=True, **body):
        return self.client.post("/api/v1/collection/sync/", data=json.dumps(body),
                                content_type="application/json", secure=secure, HTTP_X_MOONETA_KEY=key)

    def remote(self, key, **data):
        # Swap the test row between two states to simulate independent installations.
        local = self.read()
        qs = CoinSpecimen.objects.filter(pk=self.coin.pk)
        qs.update(**self.server)
        try:
            response = self.post(key, **data)
            self.server = self.read()
            if response.status_code != 200:
                raise CommandError(response.json()["error"])
            return response.json()
        finally:
            qs.update(**local)

    def sync(self, **kw):
        with patch(CLI+".remote", side_effect=self.remote), patch("getpass.getpass", return_value=self.key):
            call_command("sync_coin_collection", username="admin", directory=self.home, **kw)

    def test_auth(self):
        other = get_user_model().objects.create_user(username="other")
        CoinSpecimen.objects.create(owner=other, issue=self.issue, notes="private")
        self.client.force_login(other)
        self.assertEqual(self.post("0"*64, action="snapshot").status_code, 403)
        self.assertEqual(self.post(self.key, secure=False, action="snapshot").status_code, 400)
        reply = self.post(self.key, action="snapshot")
        self.assertEqual(len(reply.json()["snapshot"]["specimens"]), 1)
        self.assertNotContains(reply, "private")
        self.assertIn("no-store", reply["Cache-Control"])
        call_command("coin_sync_key", revoke=True)
        self.assertEqual(self.post(self.key, action="snapshot").status_code, 403)

    def test_end_to_end(self):
        self.sync(init=True)
        self.server["notes"] = "сервер"
        CoinSpecimen.objects.filter(pk=self.coin.pk).update(storage_location="ПК")
        self.sync()
        self.assertEqual(self.read()["notes"], "до")
        self.assertEqual(self.server["storage_location"], "")
        packages = json.loads((self.home/"preview.json").read_text())["packages"]
        body = packages["server"]
        self.assertEqual(self.post(self.key, action="apply", package=body, ticket="x").status_code, 409)
        token = self.remote(self.key, action="check", package=body)["ticket"]
        self.assertEqual(self.post(self.key, action="apply", package=dict(body, username="other"),
                                   ticket=token).status_code, 409)
        self.sync(apply=True)
        self.assertEqual(self.read()["notes"], "сервер")
        self.assertEqual(self.server["storage_location"], "ПК")
        self.assertEqual(CoinImportReceipt.objects.count(), 2)
        self.assertEqual(len(list(self.root.rglob("*.zip"))), 2)
        self.sync()
        self.assertFalse((self.home/"preview.json").exists())

    def test_stale(self):
        self.sync(init=True)
        self.server["notes"] = "первое"
        self.sync()
        self.server["notes"] = "второе"
        with self.assertRaises(CommandError):
            self.sync(apply=True)
        self.assertEqual(self.read()["notes"], "до")
        self.assertFalse(list(self.root.rglob("*.zip")))

    def test_conflict_retry(self):
        self.sync(init=True)
        self.server["notes"] = "сервер"
        CoinSpecimen.objects.filter(pk=self.coin.pk).update(notes="ПК")
        with patch("builtins.input", return_value="1"):
            self.sync()
        original = self.remote
        def disconnect(key, **data):
            result = original(key, **data)
            if data["action"] == "apply":
                raise CommandError("connection lost")
            return result
        with patch.object(self, "remote", side_effect=disconnect), self.assertRaises(CommandError):
            self.sync(apply=True)
        self.assertTrue((self.home/"pending.json").exists())
        self.sync(apply=True)
        self.assertEqual(self.server["notes"], "ПК")
        self.assertEqual(CoinImportReceipt.objects.count(), 1)
        self.assertEqual(len(list(self.root.rglob("*.zip"))), 1)

    def test_not_aligned(self):
        self.server["notes"] = "другая"
        with self.assertRaises(CommandError):
            self.sync(init=True)
        self.assertFalse((self.home/"baseline.json").exists())

    def web_setup(self):
        self.sync(init=True)
        self.settings_ctx2 = self.settings(MOONETA_SYNC_CLIENT_DIR=self.home)
        self.settings_ctx2.enable()
        self.addCleanup(self.settings_ctx2.disable)
        self.web = Client(HTTP_HOST="localhost")
        self.web.force_login(self.user)
        self.url = "/coins/collection/sync/"
        remote = patch(CLI+".remote", side_effect=self.remote)
        remote.start()
        self.addCleanup(remote.stop)

    def step(self, stage="preview", **fields):
        response = self.web.post(self.url, dict(device=self.key, stage=stage, **fields))
        self.assertNotContains(response, self.key)
        self.assertNotContains(response, 'role="alert"')
        return response

    def test_ui_access(self):
        self.web_setup()
        self.assertContains(self.web.get("/coins/collection/"), 'id="cs-open"')
        self.assertEqual(self.web.get(self.url).status_code, 405)
        self.assertEqual(self.web.post(self.url, REMOTE_ADDR="10.0.0.8").status_code, 403)
        self.assertEqual(self.web.post(self.url, HTTP_HOST="testserver").status_code, 403)
        self.assertEqual(Client(enforce_csrf_checks=True).post(self.url).status_code, 403)
        self.assertContains(self.step(), "Стороны совпадают")
        self.web.force_login(get_user_model().objects.create_user(username="other"))
        self.assertEqual(self.web.post(self.url).status_code, 403)
        self.assertNotContains(self.web.get("/coins/collection/"), 'id="cs-open"')

    def test_ui_conflict(self):
        self.web_setup()
        self.coin.notes = "ПК"
        self.coin.save()
        self.server["notes"] = "сайт"
        first = self.step()
        self.assertContains(first, 'data-next="resolve"')
        choice = first.context["report"]["rows"][0]["choices"][0]["key"]
        plan = self.step("resolve", token=first.context["token"], **{choice: "server"})
        self.assertContains(plan, 'data-next="apply"')
        self.assertEqual(self.read()["notes"], "ПК")
        token = plan.context["token"]
        self.assertContains(self.step("apply", token=token), "Сверка пройдена")
        self.assertEqual(self.read()["notes"], "сайт")
        self.assertTrue(list((self.home/"backups").glob("*.zip")))
        self.assertContains(self.web.post(self.url, dict(device=self.key, stage="apply", token=token)), "устарел")

    def test_ui_stale(self):
        self.web_setup()
        self.server["notes"] = "сервер"
        plan = self.step()
        self.coin.notes = "позже"
        self.coin.save()
        response = self.web.post(self.url, dict(device=self.key, stage="apply", token=plan.context["token"]))
        self.assertContains(response, 'role="alert"')
        self.assertEqual(self.read()["notes"], "позже")
        self.assertFalse((self.home/"pending.json").exists())

    def test_ui_resume(self):
        self.web_setup()
        self.coin.notes = "изменено"
        self.coin.save()
        token = self.step().context["token"]

        def disconnect(key, **data):
            result = self.remote(key, **data)
            if data["action"] == "apply":
                raise CommandError("Нет ответа")
            return result

        with patch(CLI+".remote", side_effect=disconnect):
            response = self.web.post(self.url, dict(device=self.key, stage="apply", token=token))
        self.assertContains(response, "Нет ответа")
        retry = self.step()
        self.assertContains(retry, "Незавершённая операция")
        self.assertContains(self.step("apply", token=retry.context["token"]), "Сверка пройдена")
        self.assertEqual(self.server["notes"], "изменено")
        self.assertEqual(CoinImportReceipt.objects.count(), 1)
        self.assertFalse((self.home/"pending.json").exists())

    def vault_setup(self):
        from apps.products import coin_sync_credentials as vault
        self.web_setup()
        store = {}
        mock = patch.object(vault, "win32cred")
        api = mock.start()
        self.addCleanup(mock.stop)
        api.CRED_TYPE_GENERIC = 1
        api.CRED_PERSIST_LOCAL_MACHINE = 2

        def read(name, kind, flags):
            if name not in store:
                exc = OSError()
                exc.winerror = 1168
                raise exc
            return store[name]

        api.CredRead.side_effect = read
        def write(data, flags):
            if not isinstance(data["CredentialBlob"], str):
                raise TypeError("Unicode required")
            store[data["TargetName"]] = dict(data, CredentialBlob=data["CredentialBlob"].encode("utf-16-le"))

        api.CredWrite.side_effect = write
        api.CredDelete.side_effect = lambda name, kind, flags: store.pop(name)
        return store

    def test_windows_save_replace_forget(self):
        store = self.vault_setup()
        self.step()
        self.assertFalse(store)
        self.assertEqual(self.step(remember="1")["X-Credential"], "saved")
        name, item = next(iter(store.items()))
        self.assertEqual(item["Persist"], 2)
        self.assertEqual(item["CredentialBlob"], self.key.encode("utf-16-le"))
        self.assertNotContains(self.web.get("/coins/collection/"), self.key)
        bad = self.web.post(self.url, dict(stage="preview", device="b"*64, remember="1"))
        self.assertContains(bad, 'role="alert"')
        self.assertEqual(store[name], item)
        out = StringIO()
        call_command("coin_sync_key", username="admin", stdout=out)
        self.key = out.getvalue().strip().splitlines()[-1]
        self.step(remember="1")
        self.assertNotEqual(store[name], item)
        self.assertEqual(len(store), 1)
        self.server["notes"] = "новое"
        plan = self.web.post(self.url, dict(stage="preview", saved="1"))
        self.assertNotContains(plan, self.key)
        done = self.web.post(self.url, dict(stage="apply", saved="1", token=plan.context["token"]))
        self.assertContains(done, "Сверка пройдена")
        self.assertEqual(self.read()["notes"], "новое")
        self.assertEqual(self.web.post(self.url, dict(stage="forget"))["X-Credential"], "removed")
        self.assertFalse(store)
        self.assertContains(self.step(), "Стороны совпадают")

    def test_windows_credential_formats_and_diagnostics(self):
        from apps.products import coin_sync_credentials as vault
        store = self.vault_setup()
        for value in (self.key, self.key.encode("ascii"), self.key.encode("utf-16-le")):
            store["test"] = {"CredentialBlob": value}
            self.assertEqual(vault.credential("test"), self.key)
        failure = OSError(self.key)
        failure.winerror = 1312
        for error, label in [(failure, "WinError 1312"), (TypeError(self.key), "TypeError")]:
            vault.win32cred.CredWrite.side_effect = error
            with self.assertRaises(CommandError) as caught:
                vault.credential("test", "write", self.key)
            self.assertIn("CredWrite", str(caught.exception))
            self.assertIn(label, str(caught.exception))
            self.assertNotIn(self.key, str(caught.exception))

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

    def test_ui_recheck_stale_pending(self):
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
            self.web.post(self.url, dict(device=self.key, stage="apply", token=token))
        pending = self.home / "pending.json"
        saved = pending.read_bytes()
        base = (self.home / "baseline.json").read_bytes()
        self.coin.notes = "новая запись"
        self.coin.save()
        prompt = self.unified()
        self.assertContains(prompt, 'data-next="recheck"')
        self.assertContains(prompt, "ПК")
        self.assertEqual(pending.read_bytes(), saved)
        with patch(CLI+".remote", side_effect=CommandError("Нет ответа")):
            failed = self.web.post(self.url, dict(device=self.key, stage="recheck", token=prompt.context["token"]))
        self.assertContains(failed, "Нет ответа")
        self.assertEqual(pending.read_bytes(), saved)
        preview = self.unified(prompt)
        self.assertContains(preview, 'data-next="confirm"')
        self.assertContains(preview, "новая запись")
        self.assertFalse(pending.exists())
        self.assertEqual(next(self.home.glob("superseded-*.json")).read_bytes(), saved)
        self.assertEqual((self.home / "baseline.json").read_bytes(), base)
        self.assertEqual(self.server["notes"], "изменено")
        self.assertEqual(self.read()["notes"], "новая запись")
        self.assertEqual(CoinImportReceipt.objects.count(), 1)
        self.assertContains(self.unified(), 'data-next="confirm"')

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

    def photo_setup(self):
        self.web_setup()
        self.remote_images = {}
        self.actions = []
        self.pc = self.coin.photos

        def restore(images):
            self.pc.all().delete()
            for side, raw in images.items():
                self.pc.create(side=side, image=raw, content_type="image/png")

        def transport(key, **data):
            self.actions.append(data["action"])
            local = dict(self.pc.values_list("side", "image"))
            restore(self.remote_images)
            try:
                result = self.remote(key, **data)
                self.remote_images = dict(self.pc.values_list("side", "image"))
                return result
            finally:
                restore(local)
        remote = patch(CLI+".remote", side_effect=transport)
        remote.start()
        self.addCleanup(remote.stop)

    def picture(self, color):
        from io import BytesIO
        from PIL import Image
        output = BytesIO()
        Image.new("RGB", (30, 25), color).save(output, "PNG")
        return output.getvalue()

    def photo_step(self, **args):
        return self.step("photos" if "token" in args else "preview", mode="photos", **args)

    def test_photo_transfer(self):
        self.photo_setup()
        a, b, c = (self.picture(s) for s in ("red", "blue", "white"))
        self.pc.create(side="obverse", image=a, content_type="image/png")
        self.pc.create(side="edge", image=c, content_type="image/png")
        self.remote_images = dict(reverse=b, edge=b)
        plan = self.photo_step()
        self.assertContains(plan, "Разные снимки")
        self.assertContains(plan, "data:image/jpeg;base64,", count=4)
        self.assertNotIn("photo_part", self.actions)
        self.assertEqual(self.pc.count(), 2)
        args = {r["field"]: "server" if r["side"] == "reverse" else "local" for r in plan.context["cards"]}
        with patch("apps.products.coin_sync_photos.CHUNK", 32):
            done = self.photo_step(token=plan.context["token"], **args)
        self.assertGreater(self.actions.count("photo_part"), 2)
        self.assertContains(done, "Осталось различий: 0")
        self.assertEqual(self.remote_images, dict(obverse=a, reverse=b, edge=c))
        self.assertEqual(self.remote_images, dict(self.pc.values_list("side", "image")))
        self.assertEqual(len(list(self.root.rglob("*.zip"))), 2)
        self.actions.clear()
        self.assertContains(self.photo_step(), "Фотографии совпадают")
        self.assertEqual(self.actions, ["photo_index"])
        self.assertEqual(self.pc.count(), 3)

    def test_photo_stale_and_skipped(self):
        self.photo_setup()
        self.pc.create(side="edge", image=self.picture("blue"), content_type="image/png")
        self.remote_images["edge"] = self.picture("red")
        plan = self.photo_step()
        self.photo_step(token=plan.context["token"], photo0="skip")
        plan = self.photo_step()
        self.remote_images["edge"] = self.picture("black")
        response = self.web.post(self.url, dict(mode="photos", stage="photos", device=self.key,
                                 token=plan.context["token"], photo0="local"))
        self.assertContains(response, 'role="alert"')
        self.assertNotIn("photo_part", self.actions)
        self.assertFalse(list(self.root.rglob("*.zip")))

    def test_photo_corruption_and_owner(self):
        self.photo_setup()
        from apps.products import coin_sync_photos as images
        row = images.index(self.user)[str(self.coin.sync_uuid)]
        item = dict(uid=str(self.coin.sync_uuid), issue=row["issue"], side="edge", old=None,
                    new=images.sha(b"corrupt"))
        other = get_user_model().objects.create_user(username="other")
        with self.assertRaises(CommandError):
            images.check(other, [item])
        for raw in (b"corrupt", self.picture("green")):
            with self.assertRaises(CommandError):
                images.apply(self.user, self.home, [item], lambda i: raw)
        self.assertFalse(self.pc.exists())
        self.assertFalse(list(self.root.rglob("*.zip")))

    def test_photo_does_not_block_fields(self):
        self.photo_setup()
        self.pc.create(side="edge", image=self.picture("blue"), content_type="image/png")
        self.server["notes"] = "правка"
        plan = self.step()
        self.step("apply", token=plan.context["token"])
        self.assertEqual(self.read()["notes"], "правка")
        self.assertEqual(self.pc.count(), 1)
        self.assertFalse(self.remote_images)

    def test_photo_big_and_interrupted(self):
        from io import BytesIO
        from PIL import Image
        self.photo_setup()
        buf = BytesIO()
        Image.new("RGB", (1100, 900), "gold").save(buf, "PNG", compress_level=0)
        raw = buf.getvalue()
        self.assertGreater(len(raw), 2_000_000)
        self.pc.create(side="reverse", image=raw, content_type="image/png")
        plan = self.photo_step()
        from apps.products.management.commands import sync_coin_collection as sync
        real = sync.remote

        def disconnect(key, **data):
            answer = real(key, **data)
            if data["action"] == "photo_commit":
                raise CommandError("Обрыв")
            return answer

        with patch(CLI+".remote", side_effect=disconnect):
            result = self.web.post(self.url, dict(device=self.key, mode="photos", stage="photos",
                                   token=plan.context["token"], photo0="local"))
        self.assertContains(result, "Повторите сверку фото")
        self.assertEqual(self.remote_images["reverse"], raw)
        self.assertEqual(self.actions.count("photo_part"), 3)
        self.actions.clear()
        self.assertContains(self.photo_step(), "Фотографии совпадают")
        self.assertEqual(self.actions, ["photo_index"])
        self.assertFalse(list(self.root.rglob("*.part")))
        self.assertEqual(len(list(self.root.rglob("*.zip"))), 1)

    def test_photo_ticket_and_issue(self):
        from apps.products import coin_sync_photos as images
        self.photo_setup()
        uid = str(self.coin.sync_uuid)
        row = images.index(self.user)[uid]
        item = dict(uid=uid, issue=row["issue"], side="edge", old=None,
                    new=images.sha(self.picture("red")), size=1)
        plan = self.post(self.key, action="photo_check", items=[item], username="admin").json()
        item["side"] = "obverse"
        response = self.post(self.key, action="photo_commit", items=[item], username="admin",
                             ticket=plan["ticket"])
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.post("0"*64, action="photo_index", username="admin").status_code, 403)
        self.assertEqual(self.post(self.key, action="photo_index", username="other").status_code, 409)
        item["issue"] = "invalid"
        with self.assertRaises(CommandError):
            images.check(self.user, [item])
        self.assertFalse(self.pc.exists())

    def test_photo_missing_mismatch_and_pagination(self):
        from apps.products.coin_sync_photo_ui import differences
        left = dict(photos={"edge": "a"}, issue="x")
        right = dict(photos={"edge": "b"}, issue="y")
        self.assertEqual(differences({"1": left, "2": left}, {"1": right}), ([], 0, 2))
        self.photo_setup()
        self.remote_images = dict(obverse=self.picture("red"), reverse=self.picture("green"))
        with patch("apps.products.coin_sync_photos.BATCH", 1):
            self.assertContains(self.photo_step(), "Далее")
            self.assertContains(self.photo_step(page="1"), "Назад")
        self.assertFalse(self.pc.exists())

    def unified(self, previous=None, **fields):
        if previous is None:
            return self.step(mode="all")
        return self.step(previous.context["stage"], mode="all", token=previous.context["token"], **fields)

    def rollback_ui(self, previous=None, sections=()):
        post = dict(mode="rollback", stage="rollback_preview")
        if previous:
            post.update(stage="rollback_apply", token=previous.context["token"], confirm="yes", section=sections)
        with patch(CLI+".remote", side_effect=AssertionError("network")) as remote:
            response = self.web.post(self.url, post)
            remote.assert_not_called()
        return response

    def test_rollback_reuse_and_both(self):
        from apps.products.models import CoinIssueWish, HelperGoal
        self.web_setup()
        self.unified()
        self.unified()
        self.assertEqual(len(list(self.home.glob("snapshots329/complete-*"))), 1)
        HelperGoal.objects.create(owner=self.user, issue=self.issue, quantity=0)
        CoinIssueWish.objects.create(owner=self.user, issue=self.issue)
        preview = self.rollback_ui()
        self.assertContains(self.rollback_ui(preview, ["helpers", "wishes"]), "Восстановлено")
        self.assertFalse(HelperGoal.objects.exists())
        self.assertFalse(CoinIssueWish.objects.exists())
        self.assertContains(self.rollback_ui(), "изменений нет")

    def undo_ui(self, plan=None, sections=()):
        post = dict(mode="rollback", stage="undo_preview")
        if plan:
            post.update(stage="undo_apply", token=plan.context["token"], confirm="yes", section=sections)
        with patch(CLI+".remote") as remote:
            result = self.web.post(self.url, post)
            remote.assert_not_called()
        return result

    def test_selective_photo_undo(self):
        self.web_setup()
        original = self.picture("red")
        pic = self.coin.photos.create(side="edge", image=original, content_type="image/png")
        self.unified()
        self.coin.notes = "между"
        self.coin.save()
        pic.image = self.picture("green")
        pic.save()
        plan = self.rollback_ui()
        self.assertContains(plan, "Гурт")
        self.assertContains(self.rollback_ui(plan, ["photos"]), "Восстановлено")
        self.assertEqual(self.coin.photos.get().image, original)
        self.assertEqual(self.read()["notes"], "между")
        undo = self.undo_ui()
        self.assertContains(self.undo_ui(undo, ["photos"]), "Откат отменён")
        self.assertEqual(self.coin.photos.get().image, pic.image)
        self.assertContains(self.undo_ui(), "изменились")

    def test_items_and_photos_undo(self):
        from apps.products.coin_backup import snapshot
        self.web_setup()
        self.coin.photos.create(side="obverse", image=self.picture("red"), content_type="image/png")
        self.unified()
        old = snapshot(self.user)
        self.coin.delete()
        other = CoinSpecimen.objects.create(owner=self.user, issue=self.issue, notes="новая")
        other.photos.create(side="reverse", image=self.picture("green"), content_type="image/png")
        changed = snapshot(self.user)
        plan = self.rollback_ui()
        self.assertContains(self.rollback_ui(plan, ["specimens"]), "Выберите и экземпляры")
        self.assertEqual(snapshot(self.user), changed)
        sections = ["specimens", "photos"]
        self.assertContains(self.rollback_ui(plan, sections), "Восстановлено")
        self.assertEqual(snapshot(self.user), old)
        self.assertContains(self.undo_ui(self.undo_ui(), sections), "Откат отменён")
        self.assertEqual(snapshot(self.user), changed)

    def test_rollback_stale_after_edit(self):
        self.web_setup()
        self.unified()
        self.coin.notes = "правка"
        self.coin.save()
        plan = self.rollback_ui()
        self.coin.notes = "позже"
        self.coin.save()
        self.assertContains(self.rollback_ui(plan, ["specimens"]), "изменились")
        self.assertContains(self.rollback_ui(self.rollback_ui(), ["specimens"]), "Восстановлено")
        undo = self.undo_ui()
        self.coin.notes = "сохранить"
        self.coin.save()
        self.assertContains(self.undo_ui(undo, ["specimens"]), "изменились")
        self.assertEqual(self.read()["notes"], "сохранить")

    def test_rollback_exchange_and_sale(self):
        from datetime import date
        from apps.products.coin_backup import snapshot
        from apps.products.models import CoinSpecimenExchange
        self.web_setup()
        self.unified()
        before = snapshot(self.user)
        self.coin.exchanged_on = date(2026, 1, 1)
        self.coin.save()
        received = CoinSpecimen.objects.create(owner=self.user, issue=self.issue,
            sold_on=date(2026, 1, 2), sale_price="12.50", sale_currency="EUR")
        CoinSpecimenExchange.objects.create(owner=self.user, given=self.coin, received=received)
        changed = snapshot(self.user)
        plan = self.rollback_ui()
        self.assertContains(plan, "Обмен №")
        self.assertContains(self.rollback_ui(plan, ["specimens"]), "Восстановлено")
        self.assertEqual(snapshot(self.user), before)
        self.assertContains(self.undo_ui(self.undo_ui(), ["specimens"]), "Откат отменён")
        self.assertEqual(snapshot(self.user), changed)

    def test_rollback_undo_expires_after_sync(self):
        self.web_setup()
        self.unified()
        self.coin.notes = "правка"
        self.coin.save()
        self.assertContains(self.rollback_ui(self.rollback_ui(), ["specimens"]), "Восстановлено")
        self.assertContains(self.rollback_ui(), "Отменить последний откат")
        self.assertContains(self.unified(), "Коллекция актуальна")
        self.assertNotContains(self.rollback_ui(), "Отменить последний откат")

    def test_selective_rollback(self):
        from apps.products.models import CoinIssueWish, HelperGoal
        from apps.products.coin_rollback import read
        self.web_setup()
        self.assertContains(self.rollback_ui(), "Полного снимка пока нет")
        wish = CoinIssueWish.objects.create(owner=self.user, issue=self.issue, priority=3)
        goal = HelperGoal.objects.create(owner=self.user, issue=self.issue, quantity=8)
        self.coin.photos.create(side="edge", image=self.picture("red"), content_type="image/png")
        self.assertContains(self.unified(), "Коллекция актуальна")
        point = (self.home/"last-complete.json").read_bytes()
        goal.quantity = 1
        goal.save()
        wish.delete()
        old = self.rollback_ui()
        self.assertContains(old, "Очень хочу")
        goal.quantity = 4
        goal.save()
        self.assertContains(self.rollback_ui(old, ["helpers"]), "изменились")
        self.assertFalse(list(self.home.glob("snapshots329/before-*")))
        result = self.rollback_ui(self.rollback_ui(), ["helpers"])
        self.assertContains(result, "Восстановлено")
        goal.refresh_from_db()
        self.assertEqual(goal.quantity, 8)
        self.assertFalse(CoinIssueWish.objects.exists())
        backup = read(Path(result.context["backup"]), self.user, json.loads(point)["users"], "before")
        self.assertEqual(len(backup["collection"]["photos"]), 1)
        self.assertFalse(backup["wishes"])
        goal.quantity = 7
        goal.save()
        self.assertContains(self.rollback_ui(self.rollback_ui(), ["wishes"]), "Восстановлено")
        self.assertEqual(CoinIssueWish.objects.get().priority, 3)
        goal.refresh_from_db()
        self.assertEqual(goal.quantity, 7)
        self.assertEqual((self.home/"last-complete.json").read_bytes(), point)
        self.assertEqual(self.coin.photos.count(), 1)

    def test_rollback_failed_backup_and_tamper(self):
        from apps.products.models import CoinIssueWish
        self.web_setup()
        self.unified()
        wish = CoinIssueWish.objects.create(owner=self.user, issue=self.issue, priority=1)
        plan = self.rollback_ui()
        with patch("apps.products.coin_rollback.snapshot", side_effect=OSError):
            self.assertContains(self.rollback_ui(plan, ["wishes"]), "База не изменена")
        next(self.home.glob("snapshots329/complete-*")).write_bytes(b"bad")
        self.assertContains(self.rollback_ui(plan, ["wishes"]), "База не изменена")
        self.assertTrue(CoinIssueWish.objects.filter(pk=wish.pk).exists())

    def test_unified_conflicts(self):
        self.photo_setup()
        self.coin.notes = "дома"
        self.coin.save()
        self.server["notes"] = "на сайте"
        self.pc.create(side="edge", image=self.picture("red"), content_type="image/png")
        self.remote_images["edge"] = self.picture("blue")
        self.remote_images["reverse"] = self.picture("green")
        page = self.web.get("/coins/collection/")
        self.assertNotContains(page, 'id="cs-photos"')
        self.assertContains(page, 'id="cs-progress"')
        plan = self.unified()
        self.assertContains(plan, "Разные снимки")
        self.assertContains(plan, "на сайте")
        self.assertContains(plan, "дома")
        self.assertNotIn("apply", self.actions)
        field = plan.context["report"]["rows"][0]["choices"][0]["key"]
        choices = {r["field"]: "server" if r["side"] == "reverse" else "local"
                   for r in plan.context["cards"]}
        choices[field] = "server"
        with patch("apps.products.coin_sync_photos.BATCH", 1):
            first = self.unified(plan, **choices)
            self.assertEqual(self.read()["notes"], "на сайте")
            self.assertEqual(first.context["stage"], "batch")
            second = self.unified(first)
            self.assertEqual(second.context["done"], 1)
            third = self.unified(second)
            self.assertEqual(third.context["stage"], "verify")
            done = self.unified(third)
        self.assertContains(done, "Коллекция актуальна")
        self.assertEqual(self.remote_images["edge"], self.picture("red"))
        self.assertEqual(dict(self.pc.values_list("side", "image")), self.remote_images)
        self.assertTrue(done["X-Last-Sync"])
        self.actions.clear()
        self.assertContains(self.unified(), "Коллекция актуальна")
        self.assertNotIn("photo_part", self.actions)

    def test_unified_stale_before_fields(self):
        self.photo_setup()
        self.server["notes"] = "тест"
        self.remote_images["edge"] = self.picture("red")
        plan = self.unified()
        self.remote_images["edge"] = self.picture("blue")
        result = self.web.post(self.url, dict(device=self.key, mode="all", stage="confirm",
                               token=plan.context["token"], photo0="server"))
        self.assertContains(result, "изменились")
        self.assertNotIn("apply", self.actions)
        self.assertEqual(self.read()["notes"], "до")

    def test_unified_skip(self):
        self.photo_setup()
        self.remote_images["edge"] = self.picture("red")
        plan = self.unified()
        progress = self.unified(plan, photo0="skip")
        self.assertEqual(progress.context["stage"], "verify")
        result = self.unified(progress)
        self.assertContains(result, "Остались различия")
        self.assertFalse(self.pc.exists())
        self.assertFalse((self.home/"last-complete.json").exists())

    def test_unified_fields_only(self):
        self.photo_setup()
        self.server["notes"] = "тест"
        step = self.unified(self.unified())
        self.assertEqual(step.context["stage"], "verify")
        self.assertContains(self.unified(step), "Коллекция актуальна")
        self.assertEqual(self.read()["notes"], "тест")

    def test_unified_new_with_photo(self):
        from django.db import transaction
        from uuid import uuid4
        self.web_setup()
        uid = uuid4()
        raw = self.picture("purple")

        def remote_with_new(key, **data):
            with transaction.atomic():
                CoinSpecimen.objects.filter(sync_uuid=uid).delete()
                coin = CoinSpecimen.objects.create(owner=self.user, issue=self.issue, sync_uuid=uid)
                coin.photos.create(side="obverse", content_type="image/png", image=raw)
                # Keep the remote row's id and dates stable across simulated calls.
                if not hasattr(self, "new_row"):
                    self.new_row = CoinSpecimen.objects.values().get(pk=coin.pk)
                else:
                    coin.photos.all().delete()
                    coin.delete()
                    coin = CoinSpecimen(**self.new_row)
                    coin.save_base(raw=True, force_insert=True)
                    coin.photos.create(side="obverse", content_type="image/png", image=raw)
                answer = self.remote(key, **data)
                transaction.set_rollback(True)
                return answer

        with patch(CLI+".remote", side_effect=remote_with_new):
            plan = self.unified()
            self.assertEqual(len(plan.context["cards"]), 1)
            first = self.unified(plan, photo0="server")
            coin = CoinSpecimen.objects.get(sync_uuid=uid)
            self.assertFalse(coin.photos.exists())
            done = self.unified(self.unified(first))
            self.assertContains(done, "Коллекция актуальна")
            self.assertEqual(coin.photos.get().image, raw)

    def test_unified_windows_key(self):
        self.vault_setup()
        saved = self.step(mode="all", remember="1")
        self.assertEqual(saved["X-Credential"], "saved")
        self.server["notes"] = "новая запись"
        for stage in ("preview", "confirm", "verify"):
            payload = dict(mode="all", saved="1", stage=stage)
            if stage != "preview":
                payload["token"] = response.context["token"]
            response = self.web.post(self.url, payload)
            self.assertNotContains(response, self.key)
        self.assertContains(response, "Коллекция актуальна")
        self.assertEqual(self.read()["notes"], "новая запись")

    def test_unified_photo_only_recheck_and_replay(self):
        self.photo_setup()
        self.remote_images["edge"] = self.picture("red")
        plan = self.unified()
        self.server["notes"] = "после сверки"
        response = self.web.post(self.url, dict(mode="all", device=self.key, stage="confirm",
                                 token=plan.context["token"], photo0="server"))
        self.assertContains(response, "устарел")
        self.assertFalse(self.pc.exists())
        self.server["notes"] = "до"
        batch = self.unified(self.unified(), photo0="server")
        self.assertEqual(batch.context["stage"], "batch")
        verify = self.unified(batch)
        replay = self.web.post(self.url, dict(mode="all", device=self.key, stage="batch",
                               token=batch.context["token"]))
        self.assertContains(replay, "устарел")
        self.assertContains(self.unified(verify), "Коллекция актуальна")
        self.assertEqual(self.pc.count(), 1)

    def wish_setup(self):
        from django.db import transaction
        from apps.products.models import CoinIssueWish
        self.web_setup()
        self.wishes = CoinIssueWish.objects.filter(owner=self.user)
        self.wish_model = CoinIssueWish
        self.remote_wishes = []
        self.actions = []

        def transport(key, **data):
            self.actions.append(data["action"])
            # Restore isolated server membership for each API request.
            with transaction.atomic():
                self.wishes.delete()
                for row in self.remote_wishes:
                    CoinIssueWish.objects.create(**row)
                answer = self.remote(key, **data)
                self.remote_wishes = list(self.wishes.values())
                transaction.set_rollback(True)
                return answer

        remote = patch(CLI+".remote", side_effect=transport)
        remote.start()
        self.addCleanup(remote.stop)

    def test_wish_priority_sync(self):
        self.wish_setup()
        wish = self.wish_model.objects.create(owner=self.user, issue=self.issue, priority=3)
        self.unified(self.unified(self.unified(self.unified(), wish0="keep")))
        self.assertEqual(self.remote_wishes[0]["priority"], 3)
        self.remote_wishes[0]["priority"] = 1
        wish.priority = 2
        wish.save()
        preview = self.unified()
        self.assertContains(preview, "Выберите приоритет")
        self.unified(self.unified(self.unified(preview, wish0="server")))
        wish.refresh_from_db()
        self.assertEqual(wish.priority, 1)
        wish.priority = 0
        wish.save()
        self.unified(self.unified(self.unified(self.unified(), wish0="local")))
        self.assertEqual(self.remote_wishes[0]["priority"], 0)

    def test_wishes_two_directions(self):
        self.wish_setup()
        other = CoinIssue.objects.create(issuer="Австрия", title="Евро", denomination="1 евро", year=2011)
        self.wish_model.objects.create(owner=self.user, issue=self.issue)
        self.remote_wishes = [dict(id=200, owner_id=self.user.pk, issue_id=other.pk)]
        plan = self.unified()
        self.assertContains(plan, "Хочу купить")
        self.assertContains(plan, "Австрия")
        self.assertEqual(self.wishes.count(), 1)
        self.assertNotIn("wish_apply", self.actions)
        first = self.unified(plan, wish0="keep", wish1="keep")
        self.assertEqual(first.context["stage"], "wishes")
        self.assertEqual(self.wishes.count(), 1)
        verify = self.unified(first)
        done = self.unified(verify)
        self.assertContains(done, "Хочу купить · 2")
        self.assertEqual(self.wishes.count(), 2)
        self.assertEqual({w["issue_id"] for w in self.remote_wishes}, {other.pk, self.issue.pk})
        self.assertEqual(len(list(self.root.rglob("before-wishes-*.zip"))), 2)
        self.actions.clear()
        self.assertContains(self.unified(), "Коллекция актуальна")
        self.assertNotIn("wish_apply", self.actions)

    def test_wishes_decisions(self):
        self.wish_setup()
        self.wish_model.objects.create(owner=self.user, issue=self.issue)
        self.remote_wishes = list(self.wishes.values())
        self.assertContains(self.unified(), "Хочу купить · 1")
        self.wishes.delete()
        plan = self.unified()
        self.assertContains(plan, "Снять отметку на Beget")
        self.assertContains(self.unified(self.unified(plan, wish0="skip")), "Остались различия")
        self.assertEqual(len(self.remote_wishes), 1)
        self.assertFalse(self.wishes.exists())
        restore = self.unified(self.unified(), wish0="keep")
        self.assertContains(self.unified(self.unified(restore)), "Коллекция актуальна")
        self.assertEqual(self.wishes.count(), 1)
        self.remote_wishes.clear()
        remove = self.unified(self.unified(), wish0="remove")
        self.assertContains(self.unified(self.unified(remove)), "Хочу купить · 0")
        self.assertFalse(self.wishes.exists())
        self.assertEqual(self.read()["notes"], "до")

    def test_wishes_stale_and_owner(self):
        self.wish_setup()
        other = get_user_model().objects.create_user(username="other")
        self.wish_model.objects.create(owner=other, issue=self.issue)
        self.assertContains(self.unified(), "Хочу купить · 0")
        self.assertEqual(self.post(self.key, action="wish_index", username="other").status_code, 409)
        self.wish_model.objects.create(owner=self.user, issue=self.issue)
        self.server["notes"] = "на сайте"
        plan = self.unified()
        self.wishes.delete()
        result = self.web.post(self.url, dict(device=self.key, mode="all", stage="confirm",
                               token=plan.context["token"], wish0="keep"))
        self.assertContains(result, "изменился")
        self.assertNotIn("apply", self.actions)
        self.assertEqual(self.read()["notes"], "до")
        self.assertTrue(self.wish_model.objects.filter(owner=other).exists())

    def test_wishes_ambiguous(self):
        self.wish_setup()
        self.wish_model.objects.create(owner=self.user, issue=self.issue)
        CoinIssue.objects.create(issuer="Россия", title="Рубль", denomination="1 рубль", year=1999)
        plan = self.web.post(self.url, dict(device=self.key, mode="all", stage="preview"))
        self.assertContains(plan, "Нет однозначного соответствия")
        self.assertNotContains(plan, 'name="wish0"')
        self.assertEqual(plan.context["wishlist"]["counts"]["blocked"], 1)
        self.assertFalse(self.remote_wishes)

    def test_wishes_wrong_ticket(self):
        from apps.products import coin_sync_wishes as wishes
        self.wish_setup()
        self.wish_model.objects.create(owner=self.user, issue=self.issue)
        before = wishes.index(self.user)
        package = dict(before=wishes.sync.digest(before), changes=[dict(
            issue=next(iter(before.values()))["issue"], wanted=False, pk=self.issue.pk)])
        check = self.post(self.key, action="wish_check", username="admin", package=package)
        self.assertEqual(check.status_code, 200)
        package["changes"][0]["pk"] += 1
        response = self.post(self.key, action="wish_apply", username="admin",
                             package=package, ticket=check.json()["ticket"])
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.wishes.count(), 1)

    def test_wishes_mixed_with_photo_and_card(self):
        from apps.products.models import CoinIssueWish
        from apps.products.management.commands import sync_coin_collection as sync
        self.photo_setup()
        self.server["notes"] = "сохранить желание после покупки"
        self.remote_images["edge"] = self.picture("black")
        old = sync.remote
        self.wanted_on_server = False

        def separate_lists(key, **data):
            if self.wanted_on_server:
                CoinIssueWish.objects.create(owner=self.user, issue=self.issue, pk=555)
            try:
                reply = old(key, **data)
                self.wanted_on_server = CoinIssueWish.objects.filter(owner=self.user).exists()
                return reply
            finally:
                CoinIssueWish.objects.filter(owner=self.user).delete()

        # The server has an outstanding wish for an already owned issue.
        self.wanted_on_server = True
        def server(key, **data):
            from django.db import transaction
            with transaction.atomic():
                CoinIssueWish.objects.filter(owner=self.user).delete()
                reply = separate_lists(key, **data)
                transaction.set_rollback(True)
                return reply

        with patch(CLI+".remote", side_effect=server):
            plan = self.unified()
            first = self.unified(plan, wish0="keep", photo0="server")
            self.assertEqual(first.context["stage"], "wishes")
            batch = self.unified(first)
            self.assertEqual(batch.context["stage"], "batch")
            done = self.unified(self.unified(batch))
        self.assertContains(done, "Коллекция актуальна")
        self.assertTrue(CoinIssueWish.objects.filter(owner=self.user, issue=self.issue).exists())
        self.assertEqual(self.pc.get().image, self.picture("black"))
        self.assertEqual(self.read()["notes"], self.server["notes"])

    def helpers_setup(self):
        from django.db import transaction
        from apps.products.models import (CoinHelper, HelperGoal, HelperHold, Country,
                                          CurrencySystem, Period, Denomination)
        self.web_setup()
        country = Country.objects.create(name="Россия", slug="ru")
        period = Period.objects.create(country=country, name="Период", slug="coin-1")
        system = CurrencySystem.objects.create(period=period, name="Рубль", slug="rub")
        self.denom = Denomination.objects.create(currency_system=system, name="Рубль", slug="one")
        self.tables = (CoinHelper, CoinHelper.denominations.through, HelperHold, HelperGoal)
        from apps.products.models import CoinIssueWish
        self.tables += (CoinIssueWish,)
        self.site = [[] for model in self.tables]

        def transport(key, **data):
            with transaction.atomic():
                for model in reversed(self.tables):
                    model.objects.all().delete()
                for model, records in zip(self.tables, self.site):
                    model.objects.bulk_create([model(**r) for r in records])
                result = self.remote(key, **data)
                self.site = [list(m.objects.values()) for m in self.tables]
                transaction.set_rollback(True)
                return result

        hook = patch(CLI + ".remote", side_effect=transport)
        hook.start()
        self.addCleanup(hook.stop)
        self.person = CoinHelper.objects.create(owner=self.user, name="Родственник", role="helper",
                                               invite_hash="a"*64, regular=True, commemorative=False)
        self.person.denominations.add(self.denom)
        self.hold = HelperHold.objects.create(helper=self.person, issue=self.issue, quantity=3)
        self.goal = HelperGoal.objects.create(owner=self.user, issue=self.issue, quantity=0)

    def sync_helpers(self, preview, **kwargs):
        progress = self.unified(preview, **kwargs)
        self.assertEqual(progress.context["stage"], "wishes")
        return self.unified(self.unified(progress))

    def test_trip_sync(self):
        self.helpers_setup()
        self.hold.trip = 2
        self.hold.save()
        self.sync_helpers(self.unified())
        self.assertEqual(self.site[2][0]["trip"], 2)
        self.site[2][0]["packed"] = True
        self.sync_helpers(self.unified())
        self.hold.refresh_from_db()
        self.assertTrue(self.hold.packed)
        self.assertEqual(self.hold.quantity, 3)

    def test_helpers_round_trip(self):
        self.helpers_setup()
        preview = self.unified()
        self.assertContains(preview, "Родственник")
        self.assertNotContains(preview, "a"*64)
        self.assertContains(self.sync_helpers(preview), "Помощники · 1")
        self.assertEqual(self.site[0][0]["public_id"], self.person.public_id)
        self.assertEqual(self.site[0][0]["invite_hash"], "")
        self.assertEqual(self.site[1][0]["denomination_id"], self.denom.pk)
        self.assertEqual(self.site[3][0]["quantity"], 0)
        self.site[0][0]["invite_hash"] = "b"*64
        self.site[2][0]["quantity"] = 6
        self.person.name = "Анна"
        self.person.save()
        self.goal.quantity = 9
        self.goal.save()
        self.assertContains(self.sync_helpers(self.unified()), "Коллекция актуальна")
        self.hold.refresh_from_db()
        self.assertEqual(self.hold.quantity, 6)
        self.assertEqual(self.site[0][0]["name"], "Анна")
        self.assertEqual(self.site[0][0]["invite_hash"], "b"*64)
        self.assertEqual(self.site[3][0]["quantity"], 9)
        self.assertTrue(list((self.home/"backups").glob("before-helpers-*.json")))
        self.assertContains(self.unified(), "Коллекция актуальна")

    def test_helper_conflict_skip_and_deletion(self):
        self.helpers_setup()
        self.sync_helpers(self.unified())
        self.hold.quantity = 4
        self.hold.save()
        self.site[2][0]["quantity"] = 5
        preview = self.unified()
        self.assertEqual(preview.context["helper_plan"]["counts"]["choices"], 1)
        self.assertContains(self.unified(self.unified(preview, helper0="skip")), "Остались различия")
        self.assertContains(self.sync_helpers(self.unified(), helper0="server"), "Коллекция актуальна")
        self.hold.refresh_from_db()
        self.assertEqual(self.hold.quantity, 5)
        self.person.delete()
        preview = self.unified()
        self.assertContains(preview, "Удалить на Beget")
        self.assertContains(self.sync_helpers(preview, helper0="local"), "Помощники · 0")
        self.assertFalse(self.site[0])
        self.assertFalse(self.site[2])

    def test_helper_stale_and_private(self):
        self.helpers_setup()
        preview = self.unified()
        self.hold.quantity = 7
        self.hold.save()
        rejected = self.web.post(self.url, dict(device=self.key, mode="all", stage="confirm",
                                                token=preview.context["token"]))
        self.assertContains(rejected, "Помощники или заявки изменились")
        self.assertFalse(self.site[0])
        self.assertEqual(self.post(self.key, action="helper_index", username="other").status_code, 409)
        snapshot = self.post(self.key, action="helper_index", username="admin")
        self.assertNotContains(snapshot, "invite_hash")
        self.assertNotContains(snapshot, "device_hash")
        self.assertNotContains(snapshot, "a"*64)

    def test_server_helper_new_and_stale_after_confirm(self):
        self.helpers_setup()
        self.site = [list(m.objects.values()) for m in self.tables]
        self.person.delete()
        self.goal.delete()
        step = self.unified(self.unified())
        self.site[2][0]["quantity"] = 8
        rejected = self.web.post(self.url, dict(device=self.key, mode="all", stage="wishes",
                                                token=step.context["token"]))
        self.assertContains(rejected, "Помощники или заявки изменились")
        self.assertFalse(self.tables[0].objects.exists())
        self.assertContains(self.sync_helpers(self.unified()), "Коллекция актуальна")
        self.assertEqual(self.tables[2].objects.get().quantity, 8)
        self.assertEqual(self.tables[0].objects.get().invite_hash, "")

    def test_helper_catalog_mismatch_ticket_and_owner(self):
        from apps.products import coin_sync_helpers as helpers, coin_sync_wishes as wishes
        from copy import deepcopy
        self.helpers_setup()
        original = helpers.index(self.user)
        target = deepcopy(original)
        uid = "p:" + str(self.person.public_id)
        target["values"][uid]["scope"] = ["no/such/catalog/entry"]
        package = dict(before=wishes.sync.digest(wishes.index(self.user)), changes=[],
                       helpers=dict(before=wishes.sync.digest(original), target=target))
        rejected = self.post(self.key, action="wish_check", username="admin", package=package)
        self.assertEqual(rejected.status_code, 409)
        target["values"][uid]["scope"] = original["values"][uid]["scope"]
        target["values"][uid]["name"] = "Изменение"
        answer = self.post(self.key, action="wish_check", username="admin", package=package)
        ticket = answer.json()["ticket"]
        target["values"][uid]["name"] = "Подмена"
        self.assertEqual(self.post(self.key, action="wish_apply", username="admin",
                                   package=package, ticket=ticket).status_code, 409)
        self.person.refresh_from_db()
        self.assertEqual(self.person.name, "Родственник")
        other = get_user_model().objects.create_user(username="second")
        with self.assertRaises(CommandError):
            helpers.resolve(other, original)

    def test_helper_deleted_on_server_versus_local_increase(self):
        self.helpers_setup()
        self.sync_helpers(self.unified())
        self.hold.quantity = 9
        self.hold.save()
        self.site[:3] = [[], [], []]
        preview = self.unified()
        self.assertEqual(preview.context["helper_plan"]["counts"]["choices"], 1)
        self.assertContains(self.sync_helpers(preview, helper0="local"), "Коллекция актуальна")
        self.assertEqual(self.site[2][0]["quantity"], 9)

    def test_helper_settings_conflict(self):
        self.helpers_setup()
        self.sync_helpers(self.unified())
        self.person.role = "observer"
        self.person.save()
        self.site[0][0]["commemorative"] = True
        preview = self.unified()
        self.assertEqual(preview.context["helper_plan"]["counts"]["choices"], 1)
        self.sync_helpers(preview, helper0="local")
        self.assertEqual(self.site[0][0]["role"], "observer")
        self.assertFalse(self.site[0][0]["commemorative"])

    def test_helpers_with_wishes_and_specimen(self):
        from apps.products.models import CoinIssueWish
        self.helpers_setup()
        CoinIssueWish.objects.create(owner=self.user, issue=self.issue)
        self.server["notes"] = "Изменение с сайта"
        preview = self.unified()
        done = self.sync_helpers(preview, wish0="keep")
        self.assertContains(done, "Коллекция актуальна")
        self.assertEqual(self.read()["notes"], self.server["notes"])
        self.assertEqual(self.site[4][0]["issue_id"], self.issue.pk)
        self.assertEqual(self.site[3][0]["quantity"], 0)
        self.site[4].clear()
        self.site[2].clear()
        self.site[3].clear()
        done = self.sync_helpers(self.unified(), wish0="remove", helper0="server", helper1="server")
        self.assertContains(done, "Коллекция актуальна")
        self.assertFalse(CoinIssueWish.objects.filter(owner=self.user).exists())
        self.assertFalse(self.person.reserved.exists())
        self.assertTrue(CoinSpecimen.objects.filter(pk=self.coin.pk).exists())

"""Loopback-only client for an existing step 273 checkpoint."""
import json
import re
from threading import Lock
from uuid import uuid4

from django.conf import settings
from django.core.cache import cache
from django.core.management import CommandError
from django.http import HttpResponseForbidden
from django.http.request import split_domain_port
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST

from . import coin_sync_credentials as vault
from .management.commands import sync_coin_collection as sync

lock = Lock()


def checkpoint(request):
    home = getattr(settings, "MOONETA_SYNC_CLIENT_DIR", None)
    if (not home or request.META.get("REMOTE_ADDR") not in ("127.0.0.1", "::1")
            or split_domain_port(request.get_host())[0] not in ("localhost", "127.0.0.1", "[::1]")
            or not request.user.is_authenticated or not request.user.is_active):
        return None
    try:
        state = sync.load(home / "baseline.json")
        if state["users"]["local"] == request.user.get_username():
            return state
    except (CommandError, KeyError, TypeError):
        pass


@never_cache
@require_POST
@sensitive_post_parameters()
def synchronize(request):
    state = checkpoint(request)
    if not state:
        return HttpResponseForbidden()
    if not lock.acquire(False):
        return panel(request, error="Сверка уже идёт. Подождите и повторите.")
    try:
        return process(request, state)
    except CommandError as exc:
        return panel(request, error=str(exc))
    except Exception as exc:
        return panel(request, error=f"Не удалось завершить операцию ({type(exc).__name__}). Повторите сверку для проверки состояния.")
    finally:
        lock.release()


def panel(request, **data):
    response = render(request, "coins/_sync_result.html", data)
    response["X-Checkpoint"] = vault.last_check()
    if hasattr(request, "credential_status"):
        response["X-Credential"] = request.credential_status
    return response


def without_photos(snaps):
    return {k: dict(v, specimens=[dict(r, photos=[]) for r in v["specimens"]])
            for k, v in snaps.items()}


def build_packages(request, report, snaps, users):
    choices = {i["key"]: request.POST.get(i["key"]) for r in report["rows"] for i in r["choices"]}
    decisions = dict(format="mooneta-sync-choices-v1", review_id=report["review_id"], choices=choices)
    fields = without_photos(snaps)
    packages = sync.make_packages(report, fields, decisions, users)
    for side, package in packages.items():
        package["baseline"] = {r["sync_uuid"]: sync.digest(r) for r in snaps[side]["specimens"]}
    return packages, choices


STALE_PACKAGES = {
    "Коллекция изменилась. Повторите сверку.",
    "Коллекция изменилась. Обновите выгрузки и план.",
}


def recovery_prompt(request, prefix, base, run, side):
    token = uuid4().hex
    cache.set(prefix + token, dict(stage="recheck", base=base, run_digest=sync.digest(run)), 600)
    return panel(request, stage="recheck", token=token, stale_side=side)


def process(request, state):
    if request.POST.get("mode") == "rollback":
        from .coin_rollback import view
        return view(request, state)
    home = settings.MOONETA_SYNC_CLIENT_DIR
    pending = home / "pending.json"
    users = state["users"]
    stage = request.POST.get("stage")
    name = vault.target(request.user, users)
    if stage == "forget":
        vault.credential(name, "forget")
        request.credential_status = "removed"
        return panel(request, message="Ключ удалён с этого компьютера. На Beget он продолжает действовать.")
    key = request.POST.get("device", "").strip()
    if request.POST.get("saved") == "1":
        key = vault.credential(name) or ""
        if not key:
            request.credential_status = "removed"
    sync.require(re.fullmatch("[0-9a-f]{64}", key), "Проверьте ключ устройства.")
    verified = None
    if stage == "preview" and request.POST.get("remember") == "1" and request.POST.get("saved") != "1":
        verified = sync.fetch(request.user, users["server"], key)
        vault.credential(name, "write", key)
        request.credential_status = "saved"
    prefix = f"coin-sync:{request.user.pk}:{request.session.session_key}:"
    if stage in ("mirror_server", "mirror_local", "mirror_apply", "mirror_batch"):
        from .coin_mirror import process_mirror
        return process_mirror(request, state, key, prefix + "mirror:")
    if stage == "confirm" and "decisions" in request.POST:
        try:
            values = json.loads(request.POST["decisions"])
        except ValueError:
            raise CommandError("Повреждён список решений.") from None
        sync.require(isinstance(values, dict) and all(
            re.fullmatch(r"(?:photo|wish|helper)[0-9]+|[0-9a-f-]{36}/[a-z_]+", k)
            and k not in request.POST and isinstance(v, str) for k, v in values.items()),
            "Некорректный список решений.")
        post = request.POST.copy()
        post.update(values)
        request.POST = post
    if stage == "recheck":
        from .coin_sync_all import combined
        token = prefix + request.POST.get("token", "")
        entry = cache.get(token)
        sync.require(entry and entry.get("stage") == "recheck" and pending.exists()
                     and entry["base"] == sync.digest(state), "План устарел. Повторите сверку.")
        run = sync.load(pending)
        sync.require(run["users"] == users and sync.digest(run) == entry["run_digest"],
                     "Незавершённая операция изменилась. Повторите сверку.")
        pair = sync.fetch(request.user, users["server"], key)
        response = combined(request, state, key, prefix + "all:", pair, recovery=entry["run_digest"])
        cache.delete(token)
        return response
    if request.POST.get("mode") == "all" and not (pending.exists() and stage in ("preview", "apply")):
        from .coin_sync_all import combined
        return combined(request, state, key, prefix + "all:", verified)
    if request.POST.get("mode") == "photos":
        from .coin_sync_photo_ui import process as photo_process
        return photo_process(request, state, key, prefix)
    base = sync.digest(state)
    stale = "План устарел. Повторите сверку."
    if stage == "preview":
        if pending.exists():
            run = sync.load(pending)
            sync.require(run["users"] == users, "Другой владелец незавершённой операции.")
            if state.get("completed") == sync.digest(run):
                pending.rename(home / f"completed-{uuid4()}.json")
                return panel(request, message="Сверка уже завершена. Повторите проверку.")
            data = dict(run=run, resume=True)
        else:
            pair = verified or sync.fetch(request.user, users["server"], key)
            if sync.identical(pair):
                sync.save(home / "baseline.json", dict(users=users, pair=pair))
                return panel(request, message=f"Стороны совпадают. Проверьте также файлы фотографий. Общих UUID: {len(pair['local']['specimens'])}. "
                             "Контрольная точка обновлена. Базы не изменены.")
            snaps = dict(base_local=state["pair"]["local"], base_server=state["pair"]["server"], **pair)
            # Compare specimen fields independently; retain actual side lists
            # in optimistic concurrency checks for existing rows.
            fields = without_photos(snaps)
            report = sync.review(sync.reconcile(fields), fields)
            report["photo_notice"] = any(row["photos"] for side in users for row in snaps[side]["specimens"])
            data = dict(report=report, snaps=snaps)
            if report["choice_count"]:
                return advance(request, prefix, base, data, "resolve")
    else:
        token = prefix + request.POST.get("token", "")
        entry = cache.get(token)
        sync.require(entry and entry["stage"] == stage and entry["base"] == base, stale)
        data = entry["data"]
        sync.require(pending.exists() == bool(data.get("resume")), stale)
    if "run" not in data:
        report = data["report"]
        packages, choices = build_packages(request, report, data.pop("snaps"), users)
        data.update(run=dict(users=users, packages=packages, base=base))
        for row in report["rows"]:
            for item in row["choices"]:
                item["selected"] = {"local": "ПК", "server": "Beget", "skip": "Отложить",
                                    "restore": "Восстановить"}[choices[item["key"]]]
    run = data["run"]
    if data.get("resume") and run["base"] != base and stage == "preview":
        return recovery_prompt(request, prefix, base, run, "контрольная точка")
    sync.require(run["base"] == base, stale)
    packages = run["packages"]
    side = "ПК"
    try:
        local = sync.execute(request.user, "local", packages["local"])
        side = "Beget"
        reply = sync.remote(key, action="check", package=packages["server"])
    except CommandError as exc:
        if data.get("resume") and str(exc) in STALE_PACKAGES:
            return recovery_prompt(request, prefix, base, run, side)
        raise
    if stage == "apply":
        cache.delete(token)
        messages = []
        sync.apply_run(request.user, home, run, key, reply, messages.append)
        messages.append("Повторите общую сверку для проверки фотографий.")
        return panel(request, messages=messages, applied=True)
    data.update(local=local, server=reply["result"])
    if not any(p["updates"] or p["incoming"] for p in packages.values()):
        return panel(request, **data, message="Нет изменений полей для записи. Повторите общую сверку.")
    return advance(request, prefix, base, data, "apply")


def advance(request, prefix, base, data, stage):
    token = uuid4().hex
    cache.set(prefix + token, dict(base=base, stage=stage, data=data), 600)
    return panel(request, **data, stage=stage, token=token)

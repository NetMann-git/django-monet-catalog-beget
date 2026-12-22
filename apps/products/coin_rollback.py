"""Private per-owner snapshots and local-only, selective rollback."""
import hashlib
from contextlib import suppress
import json
import re
from pathlib import Path
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

from django.conf import settings
from django.core import signing
from django.core.management import CommandError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.shortcuts import render
from django.utils import timezone

from . import coin_rollback_items as items
from . import coin_backup, coin_sync_helpers as helpers, coin_sync_wishes as wishes
from .coin_backup import require
from .management.commands import rollback_coin_helpers as offline
from .management.commands import sync_coin_collection as sync
from .models import CoinIssueWish, CoinPhotoGuide, CoinQuestion, HelperReceipt

STALE = "Данные или снимок изменились. Откройте откат заново."
SALT = "mooneta.rollback.329"


def plain(value):
    return json.loads(json.dumps(value, cls=DjangoJSONEncoder))


def snapshot(user, home, users, kind, people, wanted):
    folder = home / "snapshots329"
    folder.mkdir(mode=0o700, exist_ok=True)
    path = folder / f"{kind}-{uuid4().hex}.zip"
    path.touch(mode=0o600, exist_ok=False)
    try:
        with ZipFile(path, "w") as archive:
            collection = coin_backup.snapshot(user, archive)
            questions = []
            for question in CoinQuestion.objects.filter(owner=user).values().iterator(chunk_size=1):
                for side in ("obverse", "reverse", "edge"):
                    image = question.pop(side)
                    if image is not None:
                        archive.writestr(f"questions/{question['id']}/{side}", bytes(image))
                        question[side] = hashlib.sha256(image).hexdigest()
                questions.append(question)
            data = plain(dict(kind=kind, users=users, owner=user.pk, filename=path.name,
                              created=timezone.now(), collection=collection, helpers=people, wishes=wanted,
                              questions=questions, guides=list(CoinPhotoGuide.objects.filter(owner=user).values()),
                              receipts=list(HelperReceipt.objects.filter(owner=user).values())))
            archive.writestr("snapshot.signed", signing.dumps(data, salt=SALT, compress=True))
        require(read(path, user, users, kind) == data, "Не удалось проверить снимок.")
    except Exception:
        path.unlink(missing_ok=True)
        raise
    # The signed metadata includes the hashes of every photo. Only reuse
    # the previous complete snapshot after checking its files again.
    marker = home / "last-complete.json"
    if kind == "complete" and marker.exists():
        with suppress(CommandError, OSError, BadZipFile, KeyError, ValueError, signing.BadSignature):
            last = sync.load(marker)
            name = last.get("snapshot", "")
            if last.get("users") == users and re.fullmatch(r"complete-[0-9a-f]{32}\.zip", name):
                previous = read(folder / name, user, users, kind)
                if dict(previous, created=data["created"], filename=data["filename"]) == data:
                    path.unlink()
                    return folder / name
    return path


def read(path, user, users, kind):
    with ZipFile(path) as archive:
        data = signing.loads(archive.read("snapshot.signed").decode("ascii"), salt=SALT)
        require(data["owner"] == user.pk and data["users"] == users and data["kind"] == kind
                and data["filename"] == path.name, "Снимок принадлежит другой учётной записи или версии.")
        for row in data["collection"]["photos"]:
            coin_backup.photo_bytes(archive, row)
        for q in data["questions"]:
            for side in ("obverse", "reverse", "edge"):
                if side in q:
                    raw = archive.read(f"questions/{q['id']}/{side}")
                    require(hashlib.sha256(raw).hexdigest() == q[side], "Повреждено фото вопроса.")
        return data


@transaction.atomic
def capture(user, home, users, local, wanted, people, images):
    from .coin_sync_api import snapshot as specimen_snapshot
    from .coin_sync_photos import index
    require(plain(specimen_snapshot(user)["specimens"]) == local["specimens"]
            and helpers.index(user) == people and wishes.index(user) == wanted
            and index(user) == images, STALE)
    try:
        return snapshot(user, home, users, "complete", people, wanted)
    except (OSError, BadZipFile) as exc:
        raise CommandError("Не удалось сохранить снимок. Проверьте свободное место и повторите сверку.") from exc


def wish_changes(before, after):
    labels = dict(CoinIssueWish.Priority.choices)
    def show(item):
        return labels[item.get("priority", 0)] if item else "нет в списке"
    rows = []
    for key in sorted(before.keys() | after.keys()):
        old, new = before.get(key), after.get(key)
        if show(old) == show(new):
            continue
        issue = (new or old)["issue"]
        label = " · ".join(str(issue[k]) for k in ("issuer", "title", "year", "mint", "variety", "catalog_number") if issue.get(k))
        rows.append(f"{label} | {show(old)} → {show(new)}")
    return rows


def restore_wishes(user, before, after):
    for key in before.keys() - after.keys():
        CoinIssueWish.objects.filter(owner=user, pk=before[key]["ids"][0][0]).delete()
    for key, row in after.items():
        if key in before and before[key].get("priority", 0) == row.get("priority", 0):
            continue
        CoinIssueWish.objects.update_or_create(owner=user, issue_id=row["ids"][0][1],
                                               defaults={"priority": row.get("priority", 0)})
    actual = wishes.index(user)
    require(actual.keys() == after.keys() and not wish_changes(actual, after), STALE)


@transaction.atomic
def process(request, state):
    user = request.user
    users = state["users"]
    home = Path(settings.MOONETA_SYNC_CLIENT_DIR)
    marker = home / "last-complete.json"
    require(not (home / "pending.json").exists(), "Сначала завершите незавершённую синхронизацию.")
    last = sync.load(marker) if marker.exists() else {}
    name = last.get("snapshot", "")
    require(re.fullmatch(r"complete-[0-9a-f]{32}\.zip", name),
            "Полного снимка пока нет. Сначала завершите общую синхронизацию после установки шага 329.")
    require(last["users"] == users, STALE)
    stage = request.POST.get("stage")
    undo = stage in ("undo_preview", "undo_apply")
    apply = stage in ("rollback_apply", "undo_apply")
    people = helpers.index(user, lock=apply)
    wanted = wishes.index(user, lock=apply)
    now = coin_backup.snapshot(user)
    receipt = home / "snapshots329" / f"undo-{user.pk}.json"
    undo_info = None
    if receipt.exists():
        with suppress(signing.BadSignature, CommandError, KeyError, TypeError, ValueError):
            info = signing.loads(sync.load(receipt)["signed"], salt=SALT+".undo")
            if info["point"] == sync.digest([user.pk, last]):
                undo_info = info
    fingerprint = sync.digest([people, wanted, now])
    can_undo = bool(undo_info and undo_info["after"] == fingerprint)
    if undo:
        require(can_undo, STALE)
        name = undo_info["file"]
        require(re.fullmatch(r"before-[0-9a-f]{32}\.zip", name), STALE)
    path = home / "snapshots329" / name
    data = read(path, user, users, "before" if undo else "complete")
    cards, photos, linked = items.diff(now, data["collection"])
    target = data["helpers"]
    goal = data["wishes"]
    count, lines = offline.describe_changes(people, target)
    changes = wish_changes(wanted, goal)
    removed = [k[2:] for k in people["values"] if k.startswith("p:") and k not in target["values"]]
    groups = [("specimens", "Экземпляры и сделки", len(cards), cards),
              ("photos", "Фотографии", len(photos), photos),
              ("helpers", "Помощники и заявки", count, lines),
              ("wishes", "Хочу купить", len(changes), changes)]
    if undo:
        groups = [row for row in groups if row[0] in undo_info["sections"]]
    available = {key for key, _, n, _ in groups if n}
    version = sync.digest([user.pk, request.session.session_key, last, name, fingerprint, undo, undo_info])
    if not apply:
        return dict(groups=groups, when=last["time"], changed=bool(available), linked=linked and bool(available & {"specimens", "photos"}),
                    undo=undo, can_undo=can_undo and not undo, expired=undo_info and not can_undo,
                    removed=removed if "helpers" in available else [], token=signing.dumps(version, salt=SALT+".preview"))
    try:
        token = signing.loads(request.POST.get("token", ""), salt=SALT+".preview", max_age=600)
    except signing.BadSignature:
        raise CommandError(STALE)
    require(token == version, STALE)
    selected = set(request.POST.getlist("section"))
    require(request.POST.get("confirm") == "yes" and selected and
            selected <= {key for key, _, n, _ in groups if n}, "Подтвердите выбранные разделы.")
    if undo:
        require(selected == available == set(undo_info["sections"]), STALE)
    if linked and selected & {"specimens", "photos"}:
        require({"specimens", "photos"} <= selected, "Выберите и экземпляры, и фотографии.")
    if "helpers" in selected:
        require(not CoinQuestion.objects.filter(helper__public_id__in=removed).exists(),
                "С удаляемым помощником связаны вопросы. Откат остановлен.")
        helpers.resolve(user, target)
    if "wishes" in selected:
        rows = {**wanted, **goal}
        ids = wishes.matches([r["issue"] for r in rows.values()])
        require(all(len(r["ids"]) == 1 and ids.get(k) == r["ids"][0][1]
                    for source in (goal, wanted) for k, r in source.items()), helpers.CATALOG)
    backup = snapshot(user, home, users, "before", people, wanted)
    if selected & {"specimens", "photos"}:
        items.restore(user, now, data["collection"], path, selected)
    if "helpers" in selected:
        helpers.write(user, home, dict(target=target), people)
    if "wishes" in selected:
        restore_wishes(user, wanted, goal)
    require(sync.load(marker) == last and not (home / "pending.json").exists(), STALE)
    if undo:
        receipt.unlink()
    else:
        info = dict(point=sync.digest([user.pk, last]), file=backup.name, sections=sorted(selected),
                    after=sync.digest([helpers.index(user), wishes.index(user), coin_backup.snapshot(user)]))
        sync.save(receipt, dict(signed=signing.dumps(info, salt=SALT+".undo")))
    return dict(done=True, undone=undo, can_undo=not undo, backup=str(backup), restored=[label for k, label, _, _ in groups if k in selected])


def view(request, state):
    try:
        result = process(request, state)
    except CommandError as exc:
        result = dict(error=str(exc))
    except Exception:
        result = dict(error="Откат остановлен. Проверьте снимок и свободное место. База не изменена.")
    return render(request, "coins/_rollback_result.html", result)

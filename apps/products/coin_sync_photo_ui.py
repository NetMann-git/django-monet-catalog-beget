"""Orchestrate the local browser's photo comparison against Beget."""
import base64
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.conf import settings
from django.core.cache import cache
from django.core.management import CommandError

from . import coin_sync_photos as photos
from .coin_backup import require
from .management.commands import sync_coin_collection as sync
from .models import CoinSpecimenPhoto


def differences(local, server):
    rows = []
    blocked = equal = 0
    for uid in sorted(local.keys() | server.keys()):
        left, right = local.get(uid), server.get(uid)
        if not left or not right or left["issue"] != right["issue"]:
            blocked += len(set((left or {}).get("photos", {})) | set((right or {}).get("photos", {})))
            continue
        for side, label in CoinSpecimenPhoto.Side.choices:
            a = left["photos"].get(side)
            b = right["photos"].get(side)
            if a == b:
                equal += int(bool(a))
                continue
            rows.append(dict(uid=uid, issue=left["issue"], title=left["title"], side=side,
                             label=label, local=a, server=b, pc=left["number"], site=right["number"]))
    return rows, equal, blocked


def spec(row, origin):
    return dict(uid=row["uid"], issue=row["issue"], side=row["side"], new=row[origin],
                old=row["server" if origin == "local" else "local"])


def transfer(user, remote, selected):
    uploads, downloads = [], []
    for row, origin in selected:
        item = spec(row, origin)
        (uploads if origin == "local" else downloads).append(item)
    with TemporaryDirectory() as tmp:
        def file(item):
            return Path(tmp) / item["new"]
        for item in uploads:
            raw = photos.source(user, item)
            item["size"] = len(raw)
            file(item).write_bytes(raw)
        if downloads:
            for _, item in photos.check(user, downloads):
                raw = base64.b64decode(remote("photo_get", item=item, thumb=False)["image"], validate=True)
                require(photos.sha(raw) == item["new"], photos.STALE)
                photos.validate_image(raw)
                file(item).write_bytes(raw)
        results = []
        if uploads:
            plan = remote("photo_check", items=uploads)
            args = dict(items=uploads, ticket=plan["ticket"])
            needed = set(plan["needed"])
            for item in uploads:
                if item["new"] not in needed:
                    continue
                needed.remove(item["new"])
                raw = file(item).read_bytes()
                for n, start in enumerate(range(0, len(raw), photos.CHUNK)):
                    block = raw[start:start+photos.CHUNK]
                    remote("photo_part", **args, sha=item["new"], number=n,
                           chunk=photos.encode(block), checksum=photos.sha(block))
            results.append(("Beget", remote("photo_commit", **args)))
        if downloads:
            results.append(("ПК", photos.apply(user, settings.MOONETA_SYNC_CLIENT_DIR,
                                                downloads, lambda item: file(item).read_bytes())))
        return [f"{side} · записано {r['count']}. Копия: {r['backup'] or '—'}" for side, r in results]


def process(request, state, key, prefix):
    from .coin_sync_ui import panel
    user = request.user
    require(not (settings.MOONETA_SYNC_CLIENT_DIR / "pending.json").exists(),
            "Сначала завершите синхронизацию экземпляров.")

    def remote(action, **kw):
        return sync.remote(key, action=action, username=state["users"]["server"], **kw)

    def read_indexes():
        return photos.index(user), remote("photo_index")["coins"]

    local, server = read_indexes()
    rows, equal, blocked = differences(local, server)
    prefix += "photos:"
    stage = request.POST["stage"]
    if stage == "preview":
        page = max(0, int(request.POST.get("page", 0)))
        if page * photos.BATCH >= len(rows):
            page = 0
        start = page * photos.BATCH
        batch = rows[start:start+photos.BATCH]
        token = uuid4().hex
        cards = []
        for i, row in enumerate(batch):
            card = dict(row, field=f"photo{i}")
            if row["local"]:
                card["pc_image"] = photos.encode(photos.source(user, spec(row, "local"), True))
            if row["server"]:
                card["site_image"] = remote("photo_get", item=spec(row, "server"), thumb=True)["image"]
            cards.append(card)
        if batch:
            cache.set(prefix + token, (sync.digest(state), batch), 600)
        return panel(request, photo_review=True, cards=cards, equal=equal, blocked=blocked,
                     total=len(rows), conflicts=sum(bool(r["local"] and r["server"]) for r in rows),
                     page=page, more=start+len(batch) < len(rows),
                     stage="photos" if cards else "", token=token)
    require(stage == "photos", photos.STALE)
    token = prefix + request.POST.get("token", "")
    saved = cache.get(token)
    require(saved and saved[0] == sync.digest(state), photos.STALE)
    selected = []
    for i, row in enumerate(saved[1]):
        choice = request.POST.get(f"photo{i}")
        if choice == "skip":
            continue
        require(choice in ("local", "server") and row[choice], "Выберите источник снимка.")
        if row not in rows:
            # A completed transfer can be retried without sending its payload again.
            for index in (local, server):
                coin = index.get(row["uid"])
                require(coin and coin["issue"] == row["issue"] and
                        coin["photos"].get(row["side"]) == row[choice], photos.STALE)
            continue
        selected.append((row, choice))
    cache.delete(token)
    if not selected:
        return panel(request, message="Нет выбранных изменений для записи.")
    try:
        messages = transfer(user, remote, selected)
        after = read_indexes()
        for row, choice in selected:
            for index in after:
                coin = index.get(row["uid"])
                require(coin and coin["issue"] == row["issue"] and
                        coin["photos"].get(row["side"]) == row[choice], photos.STALE)
        remaining, _, blocked = differences(*after)
    except (CommandError, OSError, ValueError, KeyError) as exc:
        detail = str(exc) if isinstance(exc, CommandError) else "Ошибка передачи."
        raise CommandError(f"{detail} Возможна частичная запись. Повторите сверку фото.") from exc
    if not remaining and not blocked:
        try:
            pair = sync.fetch(user, state["users"]["server"], key)
            if sync.identical(pair):
                sync.save(settings.MOONETA_SYNC_CLIENT_DIR / "baseline.json", dict(users=state["users"], pair=pair))
                messages.append("Карточки совпадают. Контрольная точка обновлена.")
            else:
                messages.append("Остались различия в карточках. Сверьте экземпляры.")
        except (CommandError, OSError):
            messages.append("Фото проверены. Для обновления контрольной точки сверьте карточки.")
    messages.append(f"Проверено фото: {len(selected)}. Осталось различий: {len(remaining)}. Заблокировано: {blocked}.")
    return panel(request, messages=messages, applied=True)

"""One reviewed plan, sequential writes using the existing Beget API."""
from uuid import uuid4

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from . import coin_sync_helpers as helpers
from . import coin_sync_photos as photos
from . import coin_sync_wishes as wishes
from .coin_backup import require
from .coin_sync_photo_ui import differences, spec, transfer
from .coin_sync_ui import build_packages, panel, without_photos
from .management.commands import sync_coin_collection as sync

STALE = "План устарел. Повторите общую сверку."
SIDES = ("local", "server")


def project(indexes, report):
    # A new coin receives its actual database id only after the field import.
    left, right = (dict(i) for i in indexes)
    for row in report["rows"]:
        uid = row["uuid"]
        if row.get("defer"):
            continue
        for source, target in ((left, right), (right, left)):
            if uid in source and uid not in target:
                target[uid] = dict(source[uid], number=None, photos={})
    return differences(left, right)


def summary(report, rows):
    changes = [r for r in report["rows"] if not r.get("defer")]
    result = []
    for side in SIDES:
        result.append(dict(
            new=sum(r["status"] == ("new_server" if side == "local" else "new_local") for r in changes),
            edits=sum(any(c["action"] == "to_" + side for c in r["changes"]) for r in changes),
            photos=sum(not row[side] for row in rows)))
    return result


def success(request, state, pair, count, messages, applied, wanted, helper_count, local_wishes, local_helpers, images, diagnosis=None):
    from .coin_rollback import capture
    home = settings.MOONETA_SYNC_CLIENT_DIR
    archive = capture(request.user, home, state["users"], pair["local"], local_wishes, local_helpers, images)
    sync.save(home / "baseline.json", dict(users=state["users"], pair=pair))
    when = timezone.localtime().strftime("%d.%m.%Y %H:%M")
    sync.save(home / "last-complete.json", dict(users=state["users"], time=when, snapshot=archive.name, generation=uuid4().hex))
    response = panel(request, diagnosis=diagnosis, messages=messages, applied=applied,
                     message=f"Коллекция актуальна. Экземпляров · {len(pair['local']['specimens'])}. Фото · {count}. Хочу купить · {wanted}. Помощники · {helper_count}.")
    response["X-Last-Sync"] = when
    return response


def combined(request, state, key, prefix, verified, recovery=None):
    home = settings.MOONETA_SYNC_CLIENT_DIR
    pending = home / "pending.json"
    require(bool(recovery) == pending.exists(), STALE)
    user = request.user
    users = state["users"]
    stage = "preview" if recovery else request.POST["stage"]

    def archive_stale():
        if recovery:
            require(sync.digest(sync.load(home / "baseline.json")) == sync.digest(state)
                    and pending.exists() and sync.digest(sync.load(pending)) == recovery, STALE)
            pending.rename(home / f"superseded-{uuid4()}.json")

    def remote(action, **kwargs):
        return sync.remote(key, action=action, username=users["server"], **kwargs)

    def indexes():
        return photos.index(user), remote("photo_index")["coins"]

    def advance(next_stage, payload, **context):
        token = uuid4().hex
        cache.set(prefix + token, (next_stage, sync.digest(sync.load(home / "baseline.json")), payload), 3600 if next_stage == "confirm" else 600)
        return panel(request, token=token, stage=next_stage, **context)

    if stage == "preview":
        pair = verified or sync.fetch(user, users["server"], key)
        actual = indexes()
        snaps = dict(base_local=state["pair"]["local"], base_server=state["pair"]["server"], **pair)
        fields = without_photos(snaps)
        report = sync.review(sync.reconcile(fields), fields)
        for side, index in zip(SIDES, actual):
            require(set(index) == {r["sync_uuid"] for r in pair[side]["specimens"]}, STALE)
        wishlist = wishes.plan(user, home, users, remote)
        helper_plan = helpers.plan(user, home, users, remote)
        from .coin_sync_catalog import compare
        diagnosis = compare(remote, helper_plan, wishlist, report, pair)
        rows, equal, blocked = project(actual, report)
        if not helper_plan["rows"] and not rows and not blocked and sync.identical(pair) and not wishlist["rows"] and not wishlist["duplicates"]:
            archive_stale()
            wishes.save_common(home, users, wishlist["pair"])
            helpers.checkpoint(home, users, helper_plan["snapshots"])
            return success(request, state, pair, equal, [], False, wishlist["common"],
                           helpers.count(helper_plan["snapshots"]), wishlist["pair"]["local"],
                           helper_plan["snapshots"]["local"], actual[0], diagnosis if diagnosis["problems"] else None)
        wishlist.pop("pair")
        helper_plan.pop("snapshots")
        cards = []
        for i, row in enumerate(rows):
            card = dict(row, field=f"photo{i}")
            if row["local"] and row["server"]:
                card["pc_image"] = photos.encode(photos.source(user, spec(row, "local"), True))
                card["site_image"] = remote("photo_get", item=spec(row, "server"), thumb=True)["image"]
            cards.append(card)
        data = dict(helper_plan=helper_plan, snaps=snaps, report=report, rows=rows, wishlist=wishlist, fingerprint=sync.digest(actual))
        archive_stale()
        return advance("confirm", data, diagnosis=diagnosis, recovered=bool(recovery), helper_plan=helper_plan, unified=True, report=report, cards=cards, wishlist=wishlist,
                       summary=summary(report, rows), equal=equal, blocked=blocked,
                       conflicts=sum(bool(r["local"] and r["server"]) for r in rows),
                       deferred=sum(bool(r.get("defer")) for r in report["rows"]))

    token = prefix + request.POST.get("token", "")
    entry = cache.get(token)
    require(entry, "План устарел. Истёк срок, операция уже выполнена или процесс перезапущен. Начните новую сверку.")
    require(entry[:2] == (stage, sync.digest(state)), STALE)
    data = entry[2]
    if stage == "confirm":
        packages, _ = build_packages(request, data["report"], data["snaps"], users)
        deferred = set(packages["local"]["deferred"])
        selected = []
        for i, row in enumerate(data["rows"]):
            choice = request.POST.get(f"photo{i}")
            if choice == "skip" or row["uid"] in deferred:
                continue
            require(choice in SIDES and row[choice], "Выберите источник для каждой фотографии.")
            selected.append((row, choice))
        helper_work = helpers.prepare(request, home, users, remote, data["helper_plan"])
        work = wishes.prepare(request, home, users, remote, data["wishlist"], helper_work)
        has_wishes = any(wishes.changed(p) for p in work["packages"].values())
        changed = any(p["updates"] or p["incoming"] for p in packages.values())
        if changed:
            sync.execute(user, "local", packages["local"])
            reply = remote("check", package=packages["server"])
        elif selected or has_wishes:
            fresh = sync.fetch(user, users["server"], key)
            require(all(fresh[k]["specimens"] == data["snaps"][k]["specimens"] for k in SIDES), STALE)
        require(sync.digest(indexes()) == data["fingerprint"], photos.STALE)
        cache.delete(token)
        messages = []
        if changed:
            run = dict(users=users, packages=packages, base=sync.digest(state))
            sync.apply_run(user, home, run, key, reply, messages.append)
            # The field-only status is superseded by the final combined check.
            messages = messages[:1]
        data = dict(selected=selected, done=0, messages=messages, changed=changed or has_wishes,
                    work=work)
        if has_wishes:
            return advance("wishes", data, total=len(selected))
    elif stage == "wishes":
        cache.delete(token)
        data["messages"].extend(wishes.execute(user, home, users, remote, data["work"]))
    elif stage == "batch":
        cache.delete(token)
        batch = data["selected"][data["done"]:data["done"] + photos.BATCH]
        actual = indexes()
        for row, origin in batch:
            for index, side in zip(actual, SIDES):
                coin = index.get(row["uid"])
                require(coin and coin["issue"] == row["issue"] and
                        coin["photos"].get(row["side"]) == row[side], photos.STALE)
        data["messages"].extend(transfer(user, remote, batch))
        data["done"] += len(batch)
    elif stage == "verify":
        cache.delete(token)
        pair = sync.fetch(user, users["server"], key)
        actual = indexes()
        for row, origin in data["selected"]:
            for index in actual:
                coin = index.get(row["uid"])
                require(coin and coin["issue"] == row["issue"] and
                        coin["photos"].get(row["side"]) == row[origin], photos.STALE)
        rows, equal, blocked = differences(*actual)
        applied = bool(data["done"] or data["changed"])
        messages = data["messages"]
        wanted = wishes.read_pair(user, remote)
        for side in SIDES:
            for change in data["work"]["packages"][side]["changes"]:
                code = wishes.identity(change["issue"])
                require(all((code in wanted[s]) == change["wanted"] for s in SIDES), wishes.STALE)
                if change["wanted"]:
                    require(all(wanted[s][code].get("priority", 0) == change.get("priority", 0) for s in SIDES), wishes.STALE)
        wish_count = len(wanted["local"].keys() ^ wanted["server"].keys())
        wish_count += sum(wanted["local"][k].get("priority", 0) != wanted["server"][k].get("priority", 0)
                          for k in wanted["local"].keys() & wanted["server"].keys())
        wish_count += sum(any(len(wanted[s][k]["ids"]) != 1 for s in SIDES)
                          for k in wanted["local"].keys() & wanted["server"].keys())
        final = helpers.pair(user, remote)
        for side in SIDES:
            planned = data["work"]["packages"][side]["helpers"]
            if "target" in planned:
                require(final[side]["values"] == planned["target"]["values"], helpers.STALE)
            else:
                require(sync.digest(final[side]) == planned["before"], helpers.STALE)
        matched = helpers.checkpoint(home, users, final)
        wishes.save_common(home, users, wanted)
        if not rows and not blocked and sync.identical(pair) and not wish_count and matched:
            return success(request, state, pair, equal, messages, applied, len(wanted["local"]), helpers.count(final),
                           wanted["local"], final["local"], actual[0])
        remaining = without_photos(dict(base_local=state["pair"]["local"],
                                        base_server=state["pair"]["server"], **pair))
        report = sync.reconcile(remaining)
        count = sum(r["status"] not in ("unchanged", "new_both", "same", "missing_both")
                    for r in report["rows"])
        return panel(request, applied=applied, messages=messages,
                     message=f"Остались различия. Экземпляры · {count}. Фото · {len(rows)}. "
                             f"Хочу купить · {wish_count}. Заблокировано фото · {blocked}. " + ("" if matched else "Есть различия у помощников. ") + "Повторите сверку.")
    else:
        require(False, STALE)
    total = len(data["selected"])
    return advance("batch" if data["done"] < total else "verify", data,
                   done=data["done"], total=total)

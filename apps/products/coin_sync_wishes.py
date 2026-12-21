"""Synchronize wish membership by catalogue identity, independently of ownership."""
from collections import defaultdict
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core import signing
from django.db import transaction

from . import coin_sync_helpers as helpers
from .coin_backup import require, write_archive
from .coin_collection import ISSUE_PERIOD
from .management.commands import sync_coin_collection as sync
from .management.commands.export_coin_collection import issue_snapshot
from .management.commands.preview_coin_sync import complete, signature
from .models import CoinIssue, CoinIssueWish

STALE = "Список «Хочу купить» или каталог изменился. Повторите сверку."
SALT = "mooneta.wishes.300"
SIDES = ("local", "server")


def identity(issue):
    return sync.digest(signature(issue))


def index(user, lock=False):
    wishes = CoinIssueWish.objects.filter(owner=user).order_by("pk")
    if lock:
        list(wishes.select_for_update().values_list("pk", flat=True))
    result = {}
    for wish in wishes.select_related("issue__" + ISSUE_PERIOD + "__country"):
        issue = issue_snapshot(wish.issue)
        row = result.setdefault(identity(issue), dict(issue=issue, ids=[]))
        if wish.priority:
            row["priority"] = wish.priority
        row["ids"].append([wish.pk, wish.issue_id])
    return result


def matches(issues):
    if not issues:
        return {}
    keys = {identity(i) for i in issues if complete(i)}
    candidates = defaultdict(list)
    years = {i["year"] for i in issues if complete(i)}
    qs = CoinIssue.objects.filter(year__in=years).select_related(ISSUE_PERIOD + "__country")
    for coin in qs.iterator(chunk_size=500):
        code = identity(issue_snapshot(coin))
        if code in keys:
            candidates[code].append(coin.pk)
    return {k: ids[0] for k, ids in candidates.items() if len(ids) == 1}


def check(user, package, lock=False):
    if "helpers" in package:
        helpers.check(user, package["helpers"], lock)
    current = index(user, lock)
    require(sync.digest(current) == package["before"], STALE)
    changes = package["changes"]
    found = matches([item["issue"] for item in changes])
    require(len(found) == len(changes), "Выпуск не найден или неоднозначен. Повторите сверку.")
    seen = set()
    for item in changes:
        code = identity(item["issue"])
        require(found.get(code) == item["pk"] and code not in seen, STALE)
        rank = item.get("priority", 0)
        require(type(rank) is int and rank in CoinIssueWish.Priority.values, STALE)
        require(type(item["wanted"]) is bool, STALE)
        if item["wanted"]:
            require(code not in current or current[code].get("priority", 0) != rank, STALE)
        else:
            require(code in current and not rank, STALE)
        if code in current:
            require(len(current[code]["ids"]) == 1 and current[code]["ids"][0][1] == item["pk"], STALE)
        seen.add(code)
    return set(current)


@transaction.atomic
def apply(user, home, package):
    get_user_model().objects.select_for_update().get(pk=user.pk)
    expected = check(user, package, True)
    backups = home / "backups"
    backups.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = backups / f"before-wishes-{uuid4()}.zip"
    write_archive(path, user)
    helper_backup = None
    if "target" in package.get("helpers", {}):
        helper_backup = helpers.write(user, home, package["helpers"], helpers.index(user))
    for change in package["changes"]:
        code = identity(change["issue"])
        fields = dict(owner=user, issue_id=change["pk"])
        if change["wanted"]:
            CoinIssueWish.objects.update_or_create(**fields, defaults={"priority": change.get("priority", 0)})
            expected.add(code)
        else:
            CoinIssueWish.objects.filter(**fields).delete()
            expected.remove(code)
    require(set(index(user)) == expected, STALE)
    return dict(backup=path.name, count=len(package["changes"]), helper_backup=helper_backup)


def api(user, home, data, auth_hash):
    require(data["username"] == user.get_username(), "Другой владелец списка желаний.")
    action = data["action"]
    if action == "wish_index":
        return dict(wishes=index(user))
    if action == "wish_match":
        return dict(found=matches(data["issues"]))
    require(action in ("wish_check", "wish_apply"), "Неизвестная операция с желаниями.")
    package = data["package"]
    binding = [user.pk, auth_hash, sync.digest(package)]
    if action == "wish_check":
        check(user, package)
        return dict(ticket=signing.dumps(binding, salt=SALT))
    require(signing.loads(data["ticket"], salt=SALT, max_age=600) == binding, STALE)
    return apply(user, home, package)


def read_pair(user, remote):
    return dict(local=index(user), server=remote("wish_index")["wishes"])


def previous(home, users):
    path = home / "wishes300.json"
    if not path.exists():
        return set()
    data = sync.load(path)
    require(data["users"] == users, "Контрольная точка желаний принадлежит другой паре пользователей.")
    return set(data["common"])


def priorities(home, users):
    path = home / "wishes300.json"
    if not path.exists():
        return {}
    data = sync.load(path)
    require(data["users"] == users, STALE)
    return data.get("priorities", {})


def save_common(home, users, pair):
    left, right = pair["local"], pair["server"]
    # Preserve the last agreed membership of postponed rows only.
    old = previous(home, users)
    common = (left.keys() & right.keys()) | (old & (left.keys() ^ right.keys()))
    ranks = priorities(home, users)
    agreed = {}
    for key in common:
        value = ranks.get(key, 0)
        if key in left and key in right and left[key].get("priority", 0) == right[key].get("priority", 0):
            value = left[key].get("priority", 0)
        if value:
            agreed[key] = value
    sync.save(home / "wishes300.json", dict(users=users, common=sorted(common), priorities=agreed))


def plan(user, home, users, remote):
    pair = read_pair(user, remote)
    left, right = pair["local"], pair["server"]
    old = previous(home, users)
    ranks = priorities(home, users)
    differing = {k for k in left.keys() & right.keys()
                 if left[k].get("priority", 0) != right[k].get("priority", 0)}
    issues = [(left.get(k) or right[k])["issue"] for k in sorted((left.keys() ^ right.keys()) | differing)]
    found = dict(local=matches(issues), server=remote("wish_match", issues=issues)["found"] if issues else {})
    rows = []
    counts = dict(local=0, server=0, choices=0, blocked=0)
    for i, issue in enumerate(issues):
        code = identity(issue)
        if code in differing:
            a, b = (pair[side][code].get("priority", 0) for side in ("local", "server"))
            base = ranks.get(code, 0)
            source = "server" if a == base else "local" if b == base else ""
            blocked = any(code not in found[s] or len(pair[s][code]["ids"]) != 1 for s in SIDES)
            counts["blocked" if blocked else "choices" if not source else
                   "local" if source == "server" else "server"] += 1
            rows.append(dict(code=code, issue=issue, field=f"wish{i}", source=source,
                             priority_change=True, blocked=blocked,
                             pc=CoinIssueWish.Priority(a).label, site=CoinIssueWish.Priority(b).label))
            continue
        source = "local" if code in left else "server"
        target = "server" if source == "local" else "local"
        blocked = any(code not in found[s] for s in SIDES) or len(pair[source][code]["ids"]) != 1
        counts["blocked" if blocked else "choices" if code in old else target] += 1
        rows.append(dict(code=code, issue=issue, field=f"wish{i}", source=source,
                         rank=CoinIssueWish.Priority(pair[source][code].get("priority", 0)).label,
                         target=target, removed=code in old, blocked=blocked))
    duplicates = sum(any(len(pair[s][k]["ids"]) != 1 for s in SIDES) for k in left.keys() & right.keys())
    counts["blocked"] += duplicates
    return dict(pair=pair, rows=rows, counts=counts, found=found, common=len(left.keys() & right.keys()),
                duplicates=duplicates, base=sync.digest([sorted(old), ranks]),
                before={s: sync.digest(pair[s]) for s in SIDES})


def changed(package):
    return bool(package["changes"] or "target" in package.get("helpers", {}))


def prepare(request, home, users, remote, plan, helper_work=None):
    require(plan["base"] == sync.digest([sorted(previous(home, users)), priorities(home, users)]), STALE)
    pair = read_pair(request.user, remote)
    require(all(sync.digest(pair[s]) == plan["before"][s] for s in SIDES), STALE)
    packages = {s: dict(before=plan["before"][s], changes=[]) for s in SIDES}
    for row in plan["rows"]:
        if row["blocked"]:
            continue
        choice = request.POST.get(row["field"])
        if choice == "skip":
            continue
        if row.get("priority_change"):
            source = choice or row["source"]
            require(source in SIDES, "Выберите приоритет на ПК или Beget.")
            side = "local" if source == "server" else "server"
            packages[side]["changes"].append(dict(issue=row["issue"], wanted=True,
                priority=pair[source][row["code"]].get("priority", 0), pk=plan["found"][side][row["code"]]))
            continue
        require(choice == "keep" or (row["removed"] and choice == "remove"),
                "Выберите действие для каждого желания.")
        side = row["target"] if choice == "keep" else row["source"]
        rank = pair[row["source"]][row["code"]].get("priority", 0) if choice == "keep" else 0
        packages[side]["changes"].append(dict(issue=row["issue"], wanted=choice == "keep", priority=rank,
                                             pk=plan["found"][side][row["code"]]))
    if helper_work:
        for side in SIDES:
            packages[side]["helpers"] = helper_work[side]
    ticket = None
    if changed(packages["local"]):
        check(request.user, packages["local"])
    if changed(packages["server"]):
        ticket = remote("wish_check", package=packages["server"])["ticket"]
    return dict(packages=packages, ticket=ticket)


def execute(user, home, users, remote, work):
    packages = work["packages"]
    pair = read_pair(user, remote)
    require(all(sync.digest(pair[s]) == packages[s]["before"] for s in SIDES), STALE)
    if "helpers" in packages["local"]:
        fresh = helpers.pair(user, remote)
        require(all(sync.digest(fresh[s]) == packages[s]["helpers"]["before"] for s in SIDES), helpers.STALE)
    messages = []
    for side, label in (("server", "Beget"), ("local", "ПК")):
        package = packages[side]
        if not changed(package):
            continue
        if side == "server":
            result = remote("wish_apply", package=package, ticket=work["ticket"])
        else:
            result = apply(user, home, package)
        if result.get("helper_backup"):
            messages.append(f"Помощники · {label} · копия {result['helper_backup']}")
        messages.append(f"Хочу купить · {label} · изменений {result['count']}. Копия: {result['backup']}")
    return messages

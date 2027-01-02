"""Portable helper state. Invitation material and receipt tokens never leave their site."""
from copy import deepcopy
from uuid import UUID, uuid4

from django.db.models import Prefetch

from .coin_backup import require
from .coin_collection import ISSUE_PERIOD
from .management.commands import sync_coin_collection as sync
from .management.commands.export_coin_collection import issue_snapshot
from .management.commands.preview_coin_sync import complete
from .models import CoinHelper, Denomination, HelperGoal, HelperHold

STALE = "Помощники или заявки изменились. Повторите сверку."
CATALOG = "Нет однозначного соответствия выпуска или номинала. Изменения помощников не применены."
SIDES = ("local", "server")
PROFILE = ("name", "role", "regular", "commemorative")


def denomination(d):
    system = d.currency_system
    period = system.period
    return "/".join([period.country.slug, period.slug, system.slug, d.slug])


def index(user, lock=False):
    from .coin_sync_wishes import identity
    values, issues = {}, {}
    helpers = CoinHelper.objects.filter(owner=user).order_by("pk")
    goals = HelperGoal.objects.filter(owner=user).order_by("pk")
    held = HelperHold.objects.filter(helper__owner=user).order_by("pk")
    if lock:
        for qs in (helpers, goals, held):
            list(qs.select_for_update().values_list("pk", flat=True))
    denoms = Denomination.objects.select_related("currency_system__period__country")
    for h in helpers.prefetch_related(Prefetch("denominations", queryset=denoms)):
        values[f"p:{h.public_id}"] = dict(
            scope=sorted(denomination(d) for d in h.denominations.all()),
            **{f: getattr(h, f) for f in PROFILE})
    ids = {}
    for prefix, rows in (("g", goals), ("h", held.select_related("helper"))):
        for row in rows.select_related("issue__" + ISSUE_PERIOD + "__country"):
            issue = issue_snapshot(row.issue)
            require(complete(issue), CATALOG)
            code = identity(issue)
            require(ids.setdefault(code, row.issue_id) == row.issue_id, CATALOG)
            issues[code] = issue
            key = "g:" + code if prefix == "g" else f"h:{row.helper.public_id}:{code}"
            values[key] = row.quantity
            if prefix == "h" and row.trip:
                values[key] = [row.quantity, row.trip, row.packed]
    return dict(values=values, issues=issues)


def scope_names():
    result = {}
    for d in Denomination.objects.select_related("currency_system__period__country"):
        period = d.currency_system.period
        result[denomination(d)] = f"{period.country.name} · {period.name} · {d.name}"
    return result


def resolve(user, target, before=None):
    from .coin_sync_wishes import matches, identity
    values, issues = target["values"], target["issues"]
    required, scopes, uids = set(), set(), set()
    for key, value in values.items():
        parts = key.split(":")
        kind = parts[0]
        require(kind in ("p", "h", "g") and len(parts) == (3 if kind == "h" else 2), STALE)
        if kind == "p":
            uid = parts[1]
            require(str(UUID(uid)) == uid and set(value) == {*PROFILE, "scope"}, STALE)
            require(isinstance(value["name"], str) and 0 < len(value["name"].strip()) <= 80 and
                    value["role"] in CoinHelper.Role.values and
                    all(type(value[f]) is bool for f in PROFILE[2:]) and
                    (value["regular"] or value["commemorative"]), STALE)
            require(isinstance(value["scope"], list) and value["scope"] == sorted(set(value["scope"])), CATALOG)
            scopes.update(value["scope"])
            uids.add(uid)
        else:
            if kind == "h" and isinstance(value, list):
                require(len(value) == 3 and type(value[0]) is int and type(value[1]) is int and
                        0 < value[1] <= value[0] and type(value[2]) is bool, STALE)
                value = value[0]
            require(type(value) is int and (0 if kind == "g" else 1) <= value <= 999999999, STALE)
            if kind == "h":
                require("p:" + parts[1] in values, STALE)
            required.add(parts[-1])
    require(not CoinHelper.objects.filter(public_id__in=uids).exclude(owner=user).exists(), STALE)
    require(set(issues) == required and all(identity(v) == k for k, v in issues.items()), CATALOG)
    # Existing relations stay on their original PK. Only newly assigned
    # references need resolving. Full replacement still checks every key.
    if before is not None:
        changed = {k for k,v in values.items() if before["values"].get(k) != v}
        required = {k.split(":")[-1] for k in changed if not k.startswith("p:")}
        scopes = {d for k in changed if k.startswith("p:") for d in values[k]["scope"]}
    found = matches([issues[k] for k in required])
    require(set(found) == required, CATALOG)
    denoms = {}
    if scopes:
        for d in Denomination.objects.select_related("currency_system__period__country"):
            code = denomination(d)
            if code in scopes:
                require(code not in denoms, CATALOG)
                denoms[code] = d.pk
    require(set(denoms) == scopes, CATALOG)
    return found, denoms


def check(user, package, lock=False):
    current = index(user, lock)
    require(sync.digest(current) == package["before"], STALE)
    if "target" in package:
        resolve(user, package["target"], current)
    return current


def write(user, home, package, before):
    target = package["target"]
    ids, denoms = resolve(user, target, before)
    folder = home / "backups"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    backup = folder / f"before-helpers-{uuid4()}.json"
    sync.save(backup, dict(username=user.get_username(), snapshot=before))
    values = target["values"]
    people = {str(h.public_id): h for h in CoinHelper.objects.filter(owner=user)}
    for uid, helper in list(people.items()):
        if "p:" + uid not in values:
            helper.delete()
            del people[uid]
    for key, value in values.items():
        if not key.startswith("p:") or before["values"].get(key) == value:
            continue
        uid = key[2:]
        helper, _ = CoinHelper.objects.update_or_create(
            owner=user, public_id=uid, defaults={f: value[f] for f in PROFILE})
        helper.denominations.set([denoms[d] for d in value["scope"]])
        people[uid] = helper
    from .coin_sync_wishes import identity
    for model, query in ((HelperGoal, dict(owner=user)), (HelperHold, dict(helper__owner=user))):
        rows = model.objects.filter(**query).select_related("issue__" + ISSUE_PERIOD + "__country")
        if model is HelperHold:
            rows = rows.select_related("helper")
        for row in rows:
            prefix = "g:" if model is HelperGoal else f"h:{row.helper.public_id}:"
            if prefix + identity(issue_snapshot(row.issue)) not in values:
                row.delete()
    for key, value in values.items():
        parts = key.split(":")
        if parts[0] == "p" or before["values"].get(key) == value:
            continue
        model, query = (HelperGoal, dict(owner=user)) if parts[0] == "g" else (
            HelperHold, dict(helper=people[parts[1]]))
        defaults = dict(quantity=value)
        if model is HelperHold:
            qty, trip, packed = value if isinstance(value, list) else (value, 0, False)
            defaults = dict(quantity=qty, trip=trip, packed=packed)
        model.objects.update_or_create(**query, issue_id=ids[parts[-1]], defaults=defaults)
    require(index(user)["values"] == values, STALE)
    return backup.name


def pair(user, remote):
    return dict(local=index(user), server=remote("helper_index")["helpers"])


def previous(home, users):
    path = home / "helpers318.json"
    if not path.exists():
        return {}
    saved = sync.load(path)
    require(saved["users"] == users, "Другая пара владельцев помощников.")
    return saved["common"]


def checkpoint(home, users, snapshots):
    left, right = (snapshots[s]["values"] for s in SIDES)
    old = previous(home, users)
    common = {}
    for key in left.keys() | right.keys():
        source = left if left.get(key) == right.get(key) else old
        if key in source:
            common[key] = source[key]
    sync.save(home / "helpers318.json", dict(users=users, common=common))
    return left == right


def count(snapshots):
    return sum(k.startswith("p:") for k in snapshots["local"]["values"])


def describe(value, profile, names):
    if value is None:
        return "Нет записи"
    if isinstance(value, list):
        return f"{value[0]} шт. · в поездку {value[1]} · " + ("упаковано" if value[2] else "не упаковано")
    if not profile:
        return str(value) if value else "Без ограничений"
    role = CoinHelper.Role(value["role"]).label
    kinds = [label for f, label in (("regular", "регулярный"), ("commemorative", "юбилейный")) if value[f]]
    return f"{value['name']} · {role} · {', '.join(kinds)} · " + ", ".join(names.get(d, d) for d in value["scope"])


def plan(user, home, users, remote):
    snapshots = pair(user, remote)
    left, right = (snapshots[s]["values"] for s in SIDES)
    issues = {**snapshots["local"]["issues"], **snapshots["server"]["issues"]}
    old = previous(home, users)
    rows, counts = [], dict(local=0, server=0, choices=0)
    keys = left.keys() | right.keys()
    # Creation/deletion includes all holds of this helper, so restoring one
    # cannot silently remove their quantities or leave orphan records.
    bundles = {k[2:] for k in keys if k.startswith("p:") and (k not in left or k not in right)}
    names = scope_names() if any(k.startswith("p:") and left.get(k) != right.get(k) for k in keys) else {}
    for key in sorted(keys):
        if left.get(key) == right.get(key):
            continue
        parts = key.split(":")
        profile = parts[0] == "p"
        if parts[0] == "h" and parts[1] in bundles:
            continue
        group = [key]
        if profile and parts[1] in bundles:
            group += sorted(k for k in keys if k.startswith(f"h:{parts[1]}:"))
        label = "Помощник " + parts[1][:8] if profile else "Сколько собрать всем вместе"
        if parts[0] == "h":
            label = "Отложил · " + (left.get("p:" + parts[1]) or right["p:" + parts[1]])["name"]
        def unchanged(side):
            return all(side.get(k) == old.get(k) for k in group)
        removed = any(key not in side for side in (left, right)) and key in old
        source = "" if removed else "server" if unchanged(left) else "local" if unchanged(right) else ""
        counts[{"": "choices", "server": "local", "local": "server"}[source]] += 1
        rows.append(dict(keys=group, kind=parts[0], label=label, field=f"helper{len(rows)}", source=source,
                         issue=None if profile else issues[parts[-1]], removed=removed,
                         local=describe(left.get(key), profile, names),
                         server=describe(right.get(key), profile, names),
                         holds=[(issues[k.split(":")[-1]], describe(left.get(k), False, names), describe(right.get(k), False, names)) for k in group[1:]]))
    return dict(rows=rows, counts=counts, base=sync.digest(old),
                before={s: sync.digest(snapshots[s]) for s in SIDES}, snapshots=snapshots)


def prepare(request, home, users, remote, plan):
    require(sync.digest(previous(home, users)) == plan["base"], STALE)
    snapshots = pair(request.user, remote)
    require(all(sync.digest(snapshots[s]) == plan["before"][s] for s in SIDES), STALE)
    result = {s: deepcopy(snapshots[s]["values"]) for s in SIDES}
    for row in plan["rows"]:
        if row.get("blocked"):
            continue
        source = request.POST.get(row["field"], row["source"])
        if source == "skip":
            continue
        require(source in SIDES and (not row["source"] or source == row["source"]),
                "Выберите решение для каждого изменения помощников.")
        for key in row["keys"]:
            for side in SIDES:
                if key in snapshots[source]["values"]:
                    result[side][key] = snapshots[source]["values"][key]
                else:
                    result[side].pop(key, None)
    packages = {}
    for side in SIDES:
        package = dict(before=plan["before"][side])
        values = result[side]
        if values != snapshots[side]["values"]:
            issues = {**snapshots["local"]["issues"], **snapshots["server"]["issues"]}
            codes = {k.split(":")[-1] for k in values if not k.startswith("p:")}
            package["target"] = dict(values=values, issues={c: issues[c] for c in sorted(codes)})
        packages[side] = package
    return packages

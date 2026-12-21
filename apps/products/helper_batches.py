"""Owner-only batch operations on a signed snapshot of the displayed rows."""
import uuid
from collections import Counter

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core import signing
from django.db import transaction
from django.shortcuts import redirect

from .models import CoinIssueWish, CoinSpecimen, HelperGoal, HelperHold, HelperReceipt

STALE = "Список изменился. Ничего не записано. Проверьте обновлённые строки."
MAX_BATCH = 1000


class InvalidBatch(Exception):
    pass


def snapshot(owner, mode, rows):
    return signing.dumps([owner.pk, uuid.uuid4().hex, rows], salt="helper.317." + mode, compress=True)


def hold_state(h):
    return [h.helper_id, h.issue_id, h.quantity, h.wanted, h.goal, h.trip, h.packed]


def wish_snapshot(owner, rows):
    ids = {row["issue"].pk: row["goal"] for row in rows}
    values = {issue: (pk, priority) for issue, pk, priority in CoinIssueWish.objects.filter(
        owner=owner, issue_id__in=ids).values_list("issue_id", "pk", "priority")}
    for row in rows:
        row["priority"] = CoinIssueWish.Priority(values.get(row["issue"].pk, (None, 0))[1])
    return snapshot(owner, "goals", {str(i): [pk, ids[i], rank] for i, (pk, rank) in values.items()})


def read_count(value):
    if not value.isascii() or not value.isdecimal() or len(value) > 9:
        raise InvalidBatch("Укажите целое количество от 0 до 999999999.")
    return int(value)


def receive(request, chosen, states, token, wishes, goals, trip=False):
    owner = request.user
    if HelperReceipt.objects.filter(token=token).exists():
        raise InvalidBatch("Эта партия уже принята. Повторных экземпляров не создано.")
    entries = HelperHold.objects.select_for_update().filter(
        helper__owner=owner, pk__in=chosen).select_related("helper").order_by("pk")
    amounts = Counter()
    batch = []
    for hold in entries:
        issue = hold.issue_id
        hold.wanted = issue in wishes
        hold.goal = goals.get(issue, 1)
        if states[str(hold.pk)] != hold_state(hold):
            raise InvalidBatch(STALE)
        n = hold.trip if trip else read_count(request.POST.get(f"take_{hold.pk}", ""))
        if not 1 <= n <= hold.quantity:
            raise InvalidBatch("Количество должно быть от 1 до остатка у помощника.")
        amounts[issue] += n
        batch.append((hold, n))
    if len(batch) != len(chosen):
        raise InvalidBatch(STALE)
    total = sum(amounts.values())
    if total > MAX_BATCH:
        raise InvalidBatch("За один раз можно принять до 1000 экземпляров. Разделите партию.")
    HelperReceipt.objects.create(token=token, owner=owner, quantity=total)
    coins = []
    for hold, n in batch:
        coins.extend(CoinSpecimen(owner=owner, issue_id=hold.issue_id,
                                  source=f"Помощник · {hold.helper.name}") for _ in range(n))
        hold.quantity -= n
        if hold.quantity:
            hold.trip = max(0, hold.trip - n)
            hold.packed = False
            hold.save(update_fields=["quantity", "trip", "packed"])
        else:
            hold.delete()
    CoinSpecimen.objects.bulk_create(coins, batch_size=100)
    for issue, n in amounts.items():
        limit = goals.get(issue, 1)
        if issue not in wishes or limit == 0:
            continue
        if n >= limit:
            wishes[issue].delete()
            HelperGoal.objects.filter(owner=owner, issue_id=issue).delete()
        else:
            HelperGoal.objects.filter(owner=owner, issue_id=issue).update(quantity=limit - n)
    return f"Принято экземпляров — {total}. Выпусков — {len(amounts)}. Остатки обновлены."


@transaction.atomic
def apply(request, mode):
    owner = request.user
    uid, token, states = signing.loads(request.POST.get("batch", ""), salt="helper.317." + mode)
    chosen = request.POST.getlist("chosen")
    if mode == "trip":
        chosen = [key for key, state in states.items() if state[6]]
    if uid != owner.pk or len(set(chosen)) != len(chosen) or not set(chosen) <= states.keys():
        raise InvalidBatch(STALE)
    if not chosen:
        raise InvalidBatch("Выберите хотя бы одну строку.")
    ids = {states[k][1] for k in chosen} if mode in ("receive", "trip") else {int(k) for k in chosen}
    get_user_model().objects.select_for_update().get(pk=owner.pk)
    if mode == "trip":
        from .models import CoinHelper
        helper = CoinHelper.objects.select_for_update().filter(owner=owner, pk=states[chosen[0]][0]).first()
        current = {str(h.pk): [h.quantity, h.trip, h.packed] for h in
                   HelperHold.objects.select_for_update().filter(helper=helper, trip__gt=0)}
        if not helper or current != {k: [v[2], v[5], v[6]] for k, v in states.items()}:
            raise InvalidBatch(STALE)
    wishes = {w.issue_id: w for w in CoinIssueWish.objects.select_for_update().filter(
        owner=owner, issue_id__in=ids).order_by("pk")}
    goals = dict(HelperGoal.objects.select_for_update().filter(
        owner=owner, issue_id__in=ids).order_by("pk").values_list("issue_id", "quantity"))
    if mode in ("receive", "trip"):
        return receive(request, chosen, states, token, wishes, goals, mode == "trip")
    if request.POST.get("set_priority"):
        value = read_count(request.POST.get("priority", ""))
        if value not in CoinIssueWish.Priority.values:
            raise InvalidBatch("Выберите приоритет.")
        if any(i not in wishes or states[str(i)] != [wishes[i].pk, goals.get(i, 1), wishes[i].priority] for i in ids):
            raise InvalidBatch(STALE)
        CoinIssueWish.objects.filter(owner=owner, issue_id__in=ids).update(priority=value)
        return f"Приоритет «{CoinIssueWish.Priority(value).label}» · выпусков {len(ids)}."
    count = 0 if request.POST.get("unlimited") == "1" else read_count(request.POST.get("quantity", ""))
    for issue in sorted(ids):
        if issue not in wishes or states[str(issue)] != [wishes[issue].pk, goals.get(issue, 1), wishes[issue].priority]:
            raise InvalidBatch(STALE)
        HelperGoal.objects.update_or_create(owner=owner, issue_id=issue, defaults={"quantity": count})
    label = f"{count} шт." if count else "без ограничений."
    return f"Обновлено выпусков — {len(ids)}. Для каждого — {label}"


def submit(request, mode):
    try:
        result = apply(request, mode)
    except signing.BadSignature:
        messages.error(request, STALE)
    except InvalidBatch as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, result)
    return redirect(request.get_full_path())

"""Helper requests belong to one owner and one exact catalogue issue."""
from collections import defaultdict

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Exists, OuterRef, Sum
from django.http import HttpResponseBadRequest, JsonResponse, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from . import helper_batches, helper_trip
from .models import CoinHelper, CoinIssueWish, CoinSpecimen, HelperGoal, HelperHold


def goals(owner, ids):
    return dict(HelperGoal.objects.filter(owner=owner, issue_id__in=ids).values_list("issue_id", "quantity"))


def priorities(owner, ids):
    return {pk: CoinIssueWish.Priority(value) for pk, value in CoinIssueWish.objects.filter(
        owner=owner, issue_id__in=ids).values_list("issue_id", "priority")}


def holds(owner, ids):
    result = defaultdict(list)
    for h in HelperHold.objects.filter(helper__owner=owner, issue_id__in=ids).select_related("helper"):
        result[h.issue_id].append(h)
    return result


def attach(rows, owner):
    groups = [(row, row.get("issues", [row["issue"]])) for row in rows]
    ids = {i.pk for _, issues in groups for i in issues}
    found, limits = holds(owner, ids), goals(owner, ids)
    for row, issues in groups:
        row["holds"] = [h for i in issues for h in found[i.pk]]
        row["goal"] = limits.get(row["issue"].pk, 1)


def number(value):
    return int(value) if value.isascii() and value.isdecimal() and len(value) <= 9 else -1


@transaction.atomic
def set_goal(request):
    issue = number(request.POST.get("issue", ""))
    count = 0 if request.POST.get("unlimited") == "1" else number(request.POST.get("quantity", ""))
    if issue < 1 or count < 0:
        return HttpResponseBadRequest()
    get_object_or_404(CoinIssueWish.objects.select_for_update(), owner=request.user, issue_id=issue)
    HelperGoal.objects.update_or_create(owner=request.user, issue_id=issue, defaults={"quantity": count})
    return redirect(request.get_full_path())


def change(request, helper, issue, action):
    # All writers for the same owner/issue lock the same wish before counting.
    get_object_or_404(CoinIssueWish.objects.select_for_update(), owner_id=helper.owner_id, issue=issue)
    entries = HelperHold.objects.filter(helper__owner_id=helper.owner_id, issue=issue)
    current = entries.filter(helper=helper).first()
    old = current.quantity if current else 0
    total = entries.aggregate(n=Sum("quantity"))["n"] or 0
    goal = goals(helper.owner_id, [issue.pk]).get(issue.pk, 1)
    if action == "quantity":
        count = number(request.POST.get("quantity", ""))
        if count < 0:
            return HttpResponseBadRequest()
        if old != number(request.POST.get("expected", "")):
            return HttpResponse("Обновите список. Количество изменилось на другом устройстве.", status=409)
    else:
        count = max(1, old) if action == "reserve" else max(0, old - 1)
    total += count - old
    if goal and count > old and total > goal:
        return HttpResponse("Уже отложено нужное количество. Обновите список.", status=409)
    if count:
        defaults = {"quantity": count}
        if current and current.trip > count:
            defaults.update(trip=count, packed=False)
        HelperHold.objects.update_or_create(helper=helper, issue=issue, defaults=defaults)
    elif current:
        current.delete()
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        data = {"id": issue.pk, "marked": bool(count)}
        if action == "quantity":
            data.update(quantity=count, total=total, goal=goal)
        return JsonResponse(data)
    return redirect(request.get_full_path())


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def report(request):
    if request.method == "POST":
        return helper_batches.submit(request, "trip" if request.POST.get("action") == "trip" else "receive")
    owner = request.user
    owned = CoinSpecimen.objects.filter(owner=owner, issue_id=OuterRef("issue_id"),
        sold_on__isnull=True, exchanged_on__isnull=True, cancelled_receipt=False)
    wanted = CoinIssueWish.objects.filter(owner=owner, issue_id=OuterRef("issue_id"))
    rows = list(HelperHold.objects.filter(helper__owner=owner).select_related(
        "helper", "issue__coin_type__denomination__currency_system__period__country"
    ).annotate(owned=Exists(owned), wanted=Exists(wanted)).order_by(
        "issue__coin_type__denomination__currency_system__period__country__name",
        "-issue__year", "issue_id", "helper__name"))
    totals, people, amounts = defaultdict(int), defaultdict(int), defaultdict(int)
    limits = goals(owner, {h.issue_id for h in rows})
    for h in rows:
        totals[h.issue_id] += h.quantity
        people[h.issue_id] += 1
        amounts[h.helper_id] += h.quantity
    helpers = list(CoinHelper.objects.filter(owner=owner))
    for helper in helpers:
        helper.amount = amounts[helper.pk]
    for h in rows:
        h.denom = h.issue.coin_type.denomination
        h.period = h.denom.currency_system.period
        h.goal = limits.get(h.issue_id, 1)
        h.total = totals[h.issue_id]
        h.shared = people[h.issue_id] > 1
        h.excess = bool(h.goal and h.total > h.goal)
    trips = helper_trip.groups(owner, rows)
    filters = []
    for key, label, choice in [
        ("helper", "Помощник", lambda h: (h.helper_id, h.helper.name)),
        ("country", "Страна", lambda h: (h.period.country_id, h.period.country.name)),
        ("period", "Период", lambda h: (h.period.pk, h.period.name + " " + (h.period.catalog_years or ""))),
        ("category", "Вид чекана", lambda h: (h.issue.coin_type.category, h.issue.coin_type.get_category_display())),
        ("denom", "Номинал", lambda h: (h.denom.pk, h.denom.name)),
        ("year", "Год", lambda h: (h.issue.year, h.issue.year or "Без года")),
    ]:
        choices = {str(k): v for k, v in map(choice, rows)}
        value = request.GET.get(key, "")
        if value in choices and value:
            rows = [h for h in rows if str(choice(h)[0]) == value]
        filters.append((key, label, choices, value))
    if request.GET.get("check"):
        rows = [h for h in rows if h.excess or h.shared or h.owned or not h.wanted]
    params = request.GET.copy()
    params.pop("page", None)
    page = Paginator(rows, 50).get_page(request.GET.get("page"))
    batch = helper_batches.snapshot(owner, "receive", {
        str(h.pk): helper_batches.hold_state(h) for h in page})
    return render(request, "coins/helper_report.html", dict(
        report_tab=True, trips=trips, helpers=helpers, filters=filters, query=params.urlencode(),
        count=sum(h.quantity for h in rows), page=page, batch=batch))

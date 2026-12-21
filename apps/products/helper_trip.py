"""One editable packing list per helper. Only the owner can receive coins."""
from django.core import signing
from django.core.paginator import Paginator
from django.db.models import Sum
from django.shortcuts import redirect

from . import helper_batches, helper_totals
from .models import HelperHold


def groups(owner, rows):
    trips = {}
    for h in rows:
        if h.trip:
            group = trips.setdefault(h.helper_id, dict(helper=h.helper, items=[], planned=0, packed=0))
            group["items"].append(h)
            group["planned"] += h.trip
            if h.packed:
                group["packed"] += h.trip
    for group in trips.values():
        group["batch"] = helper_batches.snapshot(owner, "trip", {
            str(h.pk): helper_batches.hold_state(h) for h in group["items"]})
    return list(trips.values())


def view(request, helper, issues, render):
    rows = HelperHold.objects.filter(helper=helper, issue__in=issues).select_related(
        "issue__coin_type__denomination__currency_system__period__country").order_by(
        "issue__coin_type__denomination__currency_system__period__country__name",
        "issue__coin_type__denomination_id", "-issue__year", "pk")
    saving = request.method == "POST"
    page = Paginator(rows.select_for_update() if saving else rows, 50).get_page(request.GET.get("page"))
    states = {}
    for h in page:
        h.denom = h.issue.coin_type.denomination
        states[str(h.pk)] = [h.quantity, h.trip, h.packed]
    snapshot = [helper.pk, page.number, states]
    error = ""
    if saving:
        try:
            if signing.loads(request.POST.get("version", ""), salt="trip324") != snapshot:
                raise helper_batches.InvalidBatch(helper_batches.STALE)
            changes = []
            for h in page:
                key = str(h.pk)
                if request.POST.get("row_"+key) != "1":
                    raise helper_batches.InvalidBatch(helper_batches.STALE)
                qty = helper_batches.read_count(request.POST.get("qty_"+key, "")) if "go_"+key in request.POST else 0
                if qty > h.quantity or ("go_"+key in request.POST and not qty):
                    raise helper_batches.InvalidBatch("Проверьте количество. Нельзя взять больше, чем отложено.")
                h.trip, h.packed = qty, bool(qty and "bag_"+key in request.POST)
                changes.append(h)
            HelperHold.objects.bulk_update(changes, ["trip", "packed"])
            return redirect(f"{request.path}?mode=trip&page={page.number}&saved=1")
        except signing.BadSignature:
            error = helper_batches.STALE
        except helper_batches.InvalidBatch as exc:
            error = str(exc)
        # Discard pending edits, including partially validated rows.
        page = Paginator(rows.all(), 50).get_page(page.number)
        for h in page:
            h.denom = h.issue.coin_type.denomination
    return render(request, role=helper.get_role_display(), writer=True, trip=True, page=page,
                  version=signing.dumps(snapshot, salt="trip324", compress=True), error=error,
                  planned=helper_totals.summary(helper, issues, "trip"),
                  packed=rows.filter(packed=True).aggregate(n=Sum("trip"))["n"] or 0)

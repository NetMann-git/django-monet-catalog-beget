"""Owner-managed invitations and a restricted, independent guest browser."""
import hashlib
import secrets
from datetime import timedelta
from itertools import groupby

from django import forms
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.http import HttpResponseBadRequest, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods

from .coin_denominations import denomination_name_order
from .coin_periods import period_order
from .models import CoinHelper, CoinIssue, CoinSpecimen, Denomination

COOKIE = "mooneta_guest"
LIFETIME = timedelta(days=90)
PERIOD = "coin_type__denomination__currency_system__period"


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def catalogue():
    return Denomination.objects.filter(coin_types__issues__isnull=False).distinct().select_related(
        "currency_system__period__country")


class AccessForm(forms.ModelForm):
    denominations = forms.ModelMultipleChoiceField(
        queryset=Denomination.objects.none(), error_messages={"required": "Выберите хотя бы один номинал."})

    class Meta:
        model = CoinHelper
        fields = ("name", "role", "denominations")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["denominations"].queryset = catalogue()


def tree(selected):
    def order(d):
        period = d.currency_system.period
        return (period.country.name.casefold(), period.country_id, period_order(period),
                denomination_name_order(d.name), d.currency_system.name, d.pk)

    items = sorted(catalogue(), key=order)
    for d in items:
        d.checked = str(d.pk) in selected
    for country, group in groupby(items, lambda d: d.currency_system.period.country):
        periods = [(period, list(rows)) for period, rows in groupby(group, lambda d: d.currency_system.period)]
        yield country, periods


def private(response):
    response["Referrer-Policy"] = "same-origin"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
@sensitive_variables()
@transaction.atomic
def manage(request, pk=None):
    owned = CoinHelper.objects.filter(owner=request.user)
    current = get_object_or_404(owned.select_for_update(), pk=pk) if pk else None
    editing = bool(pk or "new" in request.GET)
    action = request.POST.get("action")
    form = None
    link = None
    if request.method == "POST":
        if action == "save":
            form = AccessForm(request.POST, instance=current)
            if form.is_valid():
                form.instance.owner = request.user
                helper = form.save()
                return redirect("coin_helper_edit", pk=helper.pk)
            editing = True
        elif current and action in ("issue", "revoke"):
            current.device_hash = current.invite_hash = ""
            current.expires = None
            if action == "issue":
                secret = secrets.token_urlsafe(32)
                current.invite_hash = digest(secret)
                current.expires = timezone.now() + timedelta(days=7)
                path = reverse("coin_guest", args=[current.public_id])
                origin = request.build_absolute_uri("/").rstrip("/") if settings.DEBUG else settings.SITE_URL
                link = origin.rstrip("/") + path + "#" + secret
            current.save(update_fields=["invite_hash", "device_hash", "expires"])
            if not link:
                return redirect("coin_helper_edit", pk=pk)
        else:
            return HttpResponseBadRequest()
    context = dict(helpers_tab=True, local=settings.DEBUG, link=link, editing=current)
    if editing:
        if form is None:
            form = AccessForm(instance=current)
        selected = {str(v) for v in form["denominations"].value() or []}
        context.update(form=form, countries=tree(selected))
        if current:
            context["saved_issues"] = current.reserved.order_by("-year", "pk")
    helpers = list(owned.prefetch_related("denominations__currency_system__period__country", "reserved"))
    for helper in helpers:
        helper.countries = sorted({d.currency_system.period.country.name for d in helper.denominations.all()})
        helper.status = "Доступ отключён"
        if helper.expires:
            helper.status = ("Срок истёк" if helper.expires <= timezone.now() else
                             "Подключён" if helper.device_hash else "Ожидает входа")
    context["helpers"] = helpers
    return private(render(request, "coins/helpers.html", context))


def available(helper):
    active = CoinSpecimen.objects.filter(owner_id=helper.owner_id, issue_id=OuterRef("pk"),
                                        sold_on__isnull=True, exchanged_on__isnull=True, cancelled_receipt=False)
    return CoinIssue.objects.filter(coin_type__denomination__in=helper.denominations.all()).filter(~Exists(active))


def guest_page(request, **context):
    return private(render(request, "coins/helper_guest.html", context))


@never_cache
@require_http_methods(["GET", "POST"])
@sensitive_post_parameters()
@sensitive_variables()
@transaction.atomic
def guest(request, code):
    qs = CoinHelper.objects.filter(public_id=code, owner__is_active=True, expires__gt=timezone.now())
    helper = (qs.select_for_update() if request.method == "POST" else qs).first()
    action = request.POST.get("action")
    if not helper:
        return guest_page(request, denied=True)
    if request.method == "POST" and action == "join":
        secret = request.POST.get("invite", "")
        if not helper.invite_hash or not secrets.compare_digest(helper.invite_hash, digest(secret)):
            return guest_page(request, denied=True)
        device = secrets.token_urlsafe(32)
        expiry = timezone.now() + LIFETIME
        changed = CoinHelper.objects.filter(pk=helper.pk, invite_hash=helper.invite_hash,
                                             expires__gt=timezone.now()).update(
            invite_hash="", device_hash=digest(device), expires=expiry)
        if not changed:
            return guest_page(request, denied=True)
        response = redirect("coin_guest", code=code)
        response.set_cookie(COOKIE, device, max_age=int(LIFETIME.total_seconds()), path=request.path,
                            secure=not settings.DEBUG or request.is_secure(), httponly=True, samesite="Lax")
        return private(response)
    if not helper.device_hash or not secrets.compare_digest(
            helper.device_hash, digest(request.COOKIES.get(COOKIE, ""))):
        if request.method == "POST":
            return HttpResponseForbidden()
        return guest_page(request, join=bool(helper.invite_hash), denied=not helper.invite_hash)
    writer = helper.role == CoinHelper.Role.HELPER
    issues = available(helper)
    if request.method == "POST":
        if not writer or action not in ("reserve", "undo"):
            return HttpResponseForbidden()
        value = request.POST.get("issue", "")
        if not value.isascii() or not value.isdecimal() or len(value) > 18:
            return HttpResponseBadRequest()
        issue = get_object_or_404(issues, pk=int(value))
        if action == "reserve":
            helper.reserved.add(issue)
        else:
            helper.reserved.remove(issue)
        return redirect(request.get_full_path())
    if not writer:
        reserved = CoinIssue.objects.none()
    else:
        reserved = helper.reserved.all()
    issues = issues.annotate(marked=Exists(reserved.filter(pk=OuterRef("pk"))))
    q = request.GET.get("q", "").strip()[:100]
    if q:
        issues = issues.filter(Q(title__icontains=q) | Q(denomination__icontains=q) |
                               Q(mint__icontains=q) | Q(year__icontains=q) |
                               Q(coin_type__denomination__currency_system__period__country__name__icontains=q))
    marked = writer and request.GET.get("list") == "saved"
    count = issues.filter(marked=True).count()
    page = Paginator(issues.filter(marked=marked).select_related(PERIOD + "__country").order_by(
        PERIOD + "__country__name", "-year", "denomination", "mint", "pk"), 40).get_page(request.GET.get("page"))
    return guest_page(request, writer=writer, role=helper.get_role_display(), page=page, q=q,
                      marked=marked, count=count)

"""Owner-managed invitations and a restricted, independent guest browser."""
import hashlib
import secrets
from datetime import timedelta
from itertools import groupby

from django import forms
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.http import HttpResponseBadRequest, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods

from . import helper_years
from .coin_denominations import denomination_name_order
from .coin_periods import period_order
from .models import CoinHelper, CoinIssue, CoinSpecimen, Denomination

COOKIE = "mooneta_guest"
LIFETIME = timedelta(days=90)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def permanent(helper):
    # Step 313 grants always have a deadline. Empty fields mean revoked.
    return helper.expires is None and bool(helper.invite_hash)


def signer(helper):
    # invite_hash is the random generation identifier, never the invitation.
    return signing.Signer(salt=f"mooneta.helper.315.{helper.public_id}.{helper.invite_hash}",
                          fallback_keys=[])


def invitation(helper):
    return signer(helper).signature("invite")


def device_allowed(helper, cookie):
    if not permanent(helper):
        return bool(helper.device_hash and secrets.compare_digest(helper.device_hash, digest(cookie)))
    if not cookie.isascii() or len(cookie) > 128:
        return False
    try:
        return signer(helper).unsign(cookie).startswith("browser-")
    except signing.BadSignature:
        return False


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
                current.invite_hash = secrets.token_hex(32)
            current.save(update_fields=["invite_hash", "device_hash", "expires"])
            return redirect("coin_helper_edit", pk=pk)
        else:
            return HttpResponseBadRequest()
    if current and permanent(current):
        path = reverse("coin_guest", args=[current.public_id])
        origin = request.build_absolute_uri("/").rstrip("/") if settings.DEBUG else settings.SITE_URL
        link = origin.rstrip("/") + path + "#" + invitation(current)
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
        if permanent(helper):
            helper.status = "Постоянная ссылка"
        elif helper.expires:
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
    qs = CoinHelper.objects.filter(public_id=code, owner__is_active=True).filter(
        Q(expires__gt=timezone.now()) | (Q(expires__isnull=True) & ~Q(invite_hash="")))
    helper = (qs.select_for_update() if request.method == "POST" else qs).first()
    action = request.POST.get("action")
    if not helper:
        return guest_page(request, denied=True)
    if request.method == "POST" and action == "join":
        secret = request.POST.get("invite", "")
        if permanent(helper):
            if not secret.isascii() or not secrets.compare_digest(secret, invitation(helper)):
                return guest_page(request, denied=True)
            device = signer(helper).sign("browser-" + secrets.token_urlsafe(32))
        else:
            # Previously issued one-time links keep their original restrictions.
            if not helper.invite_hash or not secrets.compare_digest(helper.invite_hash, digest(secret)):
                return guest_page(request, denied=True)
            device = secrets.token_urlsafe(32)
            changed = CoinHelper.objects.filter(pk=helper.pk, invite_hash=helper.invite_hash,
                                                 expires__gt=timezone.now()).update(
                invite_hash="", device_hash=digest(device), expires=timezone.now() + LIFETIME)
            if not changed:
                return guest_page(request, denied=True)
        response = redirect("coin_guest", code=code)
        response.set_cookie(COOKIE, device, max_age=int(LIFETIME.total_seconds()), path=request.path,
                            secure=not settings.DEBUG or request.is_secure(), httponly=True, samesite="Lax")
        return private(response)
    if not device_allowed(helper, request.COOKIES.get(COOKIE, "")):
        if request.method == "POST":
            return HttpResponseForbidden()
        return guest_page(request, join=bool(helper.invite_hash), reusable=permanent(helper),
                          denied=not helper.invite_hash)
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
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return private(JsonResponse({"id": issue.pk, "marked": action == "reserve"}))
        return redirect(request.get_full_path())
    if not writer:
        reserved = CoinIssue.objects.none()
    else:
        reserved = helper.reserved.all()
    issues = issues.annotate(marked=Exists(reserved.filter(pk=OuterRef("pk"))))
    return guest_page(request, role=helper.get_role_display(),
                      **helper_years.build(request, helper, issues, writer))

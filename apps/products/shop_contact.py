"""Public coin inquiries and the shop's manager inbox."""

from django import forms
from django.contrib import messages
from django.core.paginator import Paginator
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.vary import vary_on_headers
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from apps.appointments.forms import CallbackRequestForm
from apps.appointments.lead_guard import LeadRateLimited, save_lead
from apps.appointments.models import CallbackRequest
from apps.users.constants import ROLE_ADMIN, ROLE_MANAGER
from apps.users.decorators import role_required

from .models import Product
from .shop_sale import ACTIONS, apply_sale_action, sale_actions


SHOP_SOURCE = "coin_shop"


class CoinInquiryForm(CallbackRequestForm):
    name = forms.CharField(max_length=100, label="Ваше имя")
    comment = forms.CharField(
        required=False, max_length=2000, label="Сообщение",
        widget=forms.Textarea(attrs={"rows": 4}),
    )

    class Meta(CallbackRequestForm.Meta):
        fields = ("name", "phone", "comment")


@never_cache
@vary_on_headers("X-Shop-Contact")
@require_http_methods(["GET", "POST"])
def contact(request, slug):
    product = get_object_or_404(Product, slug=slug, is_active=True)
    is_dialog = request.headers.get("X-Shop-Contact") == "dialog"
    template = "products/_shop_contact_body.html" if is_dialog else "products/shop_contact.html"
    context = {"product": product}
    if not product.accepts_shop_inquiries:
        return render(request, template, context, status=409)

    if request.method == "GET" and request.session.pop("coin_inquiry_product_id", None) == product.pk:
        context["sent"] = True
        return render(request, template, context)

    form = CoinInquiryForm(request.POST if request.method == "POST" else None)
    context["form"] = form
    if request.method == "POST" and form.is_valid():
        inquiry = form.save(commit=False)
        inquiry.product = product
        inquiry.source = SHOP_SOURCE
        try:
            save_lead(request, inquiry)
        except LeadRateLimited as error:
            form.add_error(None, str(error))
            response = render(request, template, context, status=429)
            response["Retry-After"] = str(error.retry_after)
            return response
        if is_dialog:
            return render(request, template, {"product": product, "sent": True})
        request.session["coin_inquiry_product_id"] = product.pk
        return redirect("catalog:shop_contact", slug=product.slug)
    status = 400 if is_dialog and form.is_bound else 200
    return render(request, template, context, status=status)


@role_required(ROLE_MANAGER, ROLE_ADMIN)
@never_cache
@require_safe
def inquiries(request):
    queryset = CallbackRequest.objects.filter(source=SHOP_SOURCE).select_related(
        "product", "product__shop_buyer_inquiry",
    )
    page = Paginator(queryset.order_by("-created_at", "-pk"), 25).get_page(request.GET.get("page"))
    for inquiry in page:
        inquiry.sale_buttons = [(action, ACTIONS[action]) for action in sale_actions(inquiry)]
    return render(request, "products/shop_inquiries.html", {
        "page_obj": page, "statuses": CallbackRequest.STATUS_CHOICES,
    })


@role_required(ROLE_MANAGER, ROLE_ADMIN)
@require_POST
def update_inquiry(request, pk):
    inquiry = get_object_or_404(CallbackRequest, pk=pk, source=SHOP_SOURCE)
    status = request.POST.get("status")
    if status not in dict(CallbackRequest.STATUS_CHOICES):
        return HttpResponseBadRequest()
    inquiry.status = status
    inquiry.save(update_fields=["status", "updated_at"])
    return redirect("catalog:shop_inquiries")


@role_required(ROLE_MANAGER, ROLE_ADMIN)
@require_POST
def update_sale(request, pk):
    action = request.POST.get("action")
    if action not in ACTIONS:
        return HttpResponseBadRequest()
    inquiry = get_object_or_404(
        CallbackRequest.objects.select_related("product"), pk=pk, source=SHOP_SOURCE,
    )
    if apply_sale_action(inquiry, action):
        messages.success(request, "Статус монеты обновлён.")
    else:
        messages.error(request, "Это действие сейчас недоступно. Проверьте статус монеты и обращения.")

    url = reverse("catalog:shop_inquiries")
    page = request.POST.get("page", "")
    if page.isascii() and page.isdecimal() and len(page) <= 9:
        url += f"?page={page}"
    return redirect(f"{url}#inquiry-{pk}")

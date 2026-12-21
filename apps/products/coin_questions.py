"""Private photo questions. No public media paths or original file metadata."""
from datetime import timedelta
from io import BytesIO
from uuid import uuid4, UUID

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from PIL import Image, ImageOps

from .models import CoinQuestion

SIDES = {"obverse": "Аверс", "reverse": "Реверс", "edge": "Гурт"}


def photo_bytes(file):
    from .coin_collection import clean_specimen_photo
    data, _ = clean_specimen_photo(file)
    try:
        with Image.open(BytesIO(data)) as original:
            original.thumbnail((1800, 1800))
            image = ImageOps.exif_transpose(original).convert("RGB")
            image.info.clear()
            out = BytesIO()
            image.save(out, format="JPEG", quality=89)
            return out.getvalue()
    except (OSError, ValueError, SyntaxError) as exc:
        raise forms.ValidationError("Не удалось обработать фото.") from exc


def identifier(value):
    try:
        return UUID(value)
    except (ValueError, AttributeError, TypeError):
        raise Http404


def photo(request, rows):
    side = request.GET.get("side")
    if side not in SIDES:
        raise Http404
    item = get_object_or_404(rows.only(side), pk=identifier(request.GET["photo"]))
    data = getattr(item, side)
    if not data:
        raise Http404
    response = HttpResponse(bytes(data), content_type="image/jpeg")
    response["X-Content-Type-Options"] = "nosniff"
    response["Referrer-Policy"] = "no-referrer"
    return response


def listing(request, rows):
    page = Paginator(rows.defer(*SIDES).select_related("helper"), 10).get_page(request.GET.get("page"))
    for item in page:
        item.photos = [(s, SIDES[s]) for s in item.sides.split(",") if s in SIDES]
    return page


def guest(request, helper):
    rows = CoinQuestion.objects.filter(owner_id=helper.owner_id, helper=helper)
    if request.method == "GET" and "photo" in request.GET:
        return photo(request, rows)
    error = ""
    note = ""
    if request.method == "POST":
        key = identifier(request.POST.get("request_id"))
        note = request.POST.get("note", "").strip()
        if rows.filter(pk=key).exists():
            return redirect(request.path + "?mode=questions&sent=1")
        if CoinQuestion.objects.filter(pk=key).exists():
            return HttpResponseBadRequest()
        try:
            if len(note) > 500 or not request.FILES or set(request.FILES) - SIDES.keys():
                raise forms.ValidationError("Добавьте хотя бы одно фото и оставьте не более 500 символов.")
            if rows.filter(created__gte=timezone.now()-timedelta(days=1)).count() >= 30:
                raise forms.ValidationError("За сутки можно отправить до 30 монет. Попробуйте позже.")
            images = {s: photo_bytes(request.FILES[s]) for s in SIDES if s in request.FILES}
        except forms.ValidationError as exc:
            error = " ".join(exc.messages)
        else:
            CoinQuestion.objects.create(pk=key, helper=helper, sender=helper.name, owner_id=helper.owner_id,
                                        note=note, sides=",".join(images), **images)
            return redirect(request.path + "?mode=questions&sent=1")
    return render(request, "coins/helper_guest.html", dict(
        role=helper.get_role_display(), writer=True, questions=True, request_id=uuid4(), note=note,
        photo_error=error, sides=SIDES.items(), page=listing(request, rows)))


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def inbox(request):
    rows = CoinQuestion.objects.filter(owner=request.user)
    if request.method == "GET" and "photo" in request.GET:
        return photo(request, rows)
    if request.method == "POST":
        item = get_object_or_404(rows.defer(*SIDES).select_for_update(), pk=identifier(request.POST.get("item")))
        action = request.POST.get("action")
        status = request.POST.get("status")
        reply = request.POST.get("reply", "").strip()
        if action == "delete" and request.POST.get("confirm") == "yes":
            item.delete()
            messages.success(request, "Запрос и фотографии удалены.")
        elif action == "answer" and status in CoinQuestion.Status.values[1:] and len(reply) <= 1000:
            if status == "answer" and not reply:
                messages.error(request, "Введите текст ответа или выберите другое решение.")
            else:
                item.status, item.reply, item.answered = status, reply, timezone.now()
                item.save(update_fields=["status", "reply", "answered"])
                messages.success(request, "Ответ сохранён.")
        else:
            return HttpResponseBadRequest()
        return redirect(request.get_full_path())
    pending = rows.filter(status="new")
    return render(request, "coins/question_inbox.html", dict(
        inbox_tab=True, unanswered=pending.count(), choices=CoinQuestion.Status.choices[1:],
        page=listing(request, pending if request.GET.get("new") else rows)))

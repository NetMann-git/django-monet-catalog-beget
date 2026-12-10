from io import BytesIO

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Exists, F, OuterRef, Q
from django.http import HttpResponse, HttpResponseBadRequest, HttpResponseNotFound
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe
from PIL import Image

from .models import CoinIssue, CoinIssueWish, CoinSpecimen, CoinSpecimenPhoto, CoinType, Country, Period


ISSUE_PERIOD = "coin_type__denomination__currency_system__period"
MODES = [
    ("issues", "По выпускам"),
    ("years", "По годам"),
    ("types", "По типам"),
]
STATUSES = [
    ("owned", "Есть"),
    ("missing", "Нет"),
    ("wanted", "Хочу"),
    ("duplicates", "Дубли"),
]


class CollectionFilters(forms.Form):
    country = forms.ModelChoiceField(label="Страна", queryset=Country.objects.none(), required=False,
                                     to_field_name="slug", empty_label="Все страны")
    period = forms.ModelChoiceField(label="Период", queryset=Period.objects.none(), required=False,
                                    empty_label="Все периоды")
    category = forms.ChoiceField(label="Вид чекана", choices=[("", "Все виды"), *CoinType.Category.choices,
                                                             ("uncategorized", "Без категории")],
                                 required=False)
    mode = forms.ChoiceField(label="Учитывать", choices=MODES, required=False)
    status = forms.ChoiceField(label="Статус", choices=[("", "Все статусы"), *STATUSES], required=False)

    def __init__(self, data):
        super().__init__(data)
        self.fields["country"].queryset = Country.objects.filter(
            periods__currency_systems__denominations__coin_types__issues__isnull=False,
        ).distinct()
        self.fields["period"].queryset = Period.objects.filter(
            currency_systems__denominations__coin_types__issues__isnull=False,
        ).select_related("country").distinct().order_by("country__name", "name", "pk")
        self.fields["period"].label_from_instance = lambda period: " · ".join(
            filter(None, (period.country.name, period.name, period.catalog_years)),
        )

    def clean(self):
        data = super().clean()
        country, period = data.get("country"), data.get("period")
        if country and period and period.country_id != country.pk:
            self.add_error("period", "Выберите период этой страны или «Все периоды».")
        return data


class SpecimenForm(forms.ModelForm):
    class Meta:
        model = CoinSpecimen
        fields = ("condition", "finish", "purchase_date", "purchase_price", "source", "notes")
        widgets = {
            "purchase_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "notes": forms.Textarea(attrs={"rows": 4}),
        }


PHOTO_CONTENT_TYPES = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
}
MAX_PHOTO_BYTES = 8 * 1024 * 1024
MAX_PHOTO_PIXELS = 25_000_000


class SpecimenPhotoForm(forms.Form):
    photo = forms.FileField(
        label="Фотография",
        widget=forms.ClearableFileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}),
    )

    def clean_photo(self):
        upload = self.cleaned_data["photo"]
        if upload.size > MAX_PHOTO_BYTES:
            raise forms.ValidationError("Размер файла должен быть не больше 8 МБ.")

        data = upload.read(MAX_PHOTO_BYTES + 1)
        if len(data) > MAX_PHOTO_BYTES:
            raise forms.ValidationError("Размер файла должен быть не больше 8 МБ.")

        try:
            with Image.open(BytesIO(data), formats=list(PHOTO_CONTENT_TYPES)) as image:
                if image.width * image.height > MAX_PHOTO_PIXELS:
                    raise forms.ValidationError("Разрешение должно быть не больше 25 мегапикселей.")
                if getattr(image, "is_animated", False):
                    raise forms.ValidationError("Выберите фотографию без анимации.")
                content_type = PHOTO_CONTENT_TYPES[image.format]
                image.verify()
            with Image.open(BytesIO(data), formats=list(PHOTO_CONTENT_TYPES)) as image:
                image.load()
        except Image.DecompressionBombError as error:
            raise forms.ValidationError("Разрешение должно быть не больше 25 мегапикселей.") from error
        except (OSError, EOFError, SyntaxError, ValueError) as error:
            raise forms.ValidationError("Загрузите исправную фотографию JPEG, PNG или WebP.") from error
        return data, content_type


def with_collection_status(issues, owner):
    return issues.annotate(
        owned_count=Count("specimens", filter=Q(specimens__owner=owner)),
        wanted=Exists(CoinIssueWish.objects.filter(owner=owner, issue_id=OuterRef("pk"))),
    )


def collection_groups(issues, mode):
    groups = {}
    for issue in issues:
        if mode == "types":
            key = issue.coin_type_id
        elif mode == "years" and issue.year is not None:
            key = (issue.coin_type_id, issue.year)
        else:
            key = (issue.pk,)
        group = groups.setdefault(key, {
            "issue": issue, "issues": [], "owned_count": 0, "wanted": False, "duplicates": False,
        })
        group["issues"].append(issue)
        group["owned_count"] += issue.owned_count
        group["wanted"] |= issue.wanted
        group["duplicates"] |= issue.owned_count > 1
    return list(groups.values())


@login_required(login_url="users:login")
@never_cache
def index(request):
    params = request.GET.copy()
    if not params.get("mode"):
        params["mode"] = "issues"
    filters = CollectionFilters(params)
    groups = []
    mode = "issues"
    status = ""
    if filters.is_valid():
        country, period = filters.cleaned_data["country"], filters.cleaned_data["period"]
        category = filters.cleaned_data["category"]
        mode, status = filters.cleaned_data["mode"], filters.cleaned_data["status"]
        issues = CoinIssue.objects.filter(coin_type__isnull=False)
        if country:
            issues = issues.filter(**{ISSUE_PERIOD + "__country": country})
        if period:
            issues = issues.filter(**{ISSUE_PERIOD: period})
        if category:
            issues = issues.filter(coin_type__category="" if category == "uncategorized" else category)
        issues = with_collection_status(issues, request.user).select_related(
            ISSUE_PERIOD + "__country",
        ).only(
            "year", "mint", "variety", "coin_type__title", "coin_type__issue_range",
            ISSUE_PERIOD + "__name", ISSUE_PERIOD + "__country__name",
        ).order_by(F("year").desc(nulls_last=True), "coin_type__title", "mint", "variety", "pk")
        groups = collection_groups(issues.iterator(), mode)

    status_matches = {
        "owned": lambda group: group["owned_count"] > 0,
        "missing": lambda group: group["owned_count"] == 0,
        "wanted": lambda group: group["wanted"],
        "duplicates": lambda group: group["duplicates"],
    }
    visible = list(filter(status_matches[status], groups)) if status else groups
    page = Paginator(visible, 40).get_page(request.GET.get("page"))
    for group in page:
        group["period"] = group["issue"].coin_type.denomination.currency_system.period
    params.pop("page", None)
    return render(request, "coins/collection.html", {
        "filters": filters, "page": page, "mode": mode, "query": params.urlencode(),
        "total": len(groups),
        "owned": sum(group["owned_count"] > 0 for group in groups),
        "specimens": sum(group["owned_count"] for group in groups),
    })


@login_required(login_url="users:login")
@require_POST
@never_cache
def quick_add(request, pk):
    issue = get_object_or_404(CoinIssue, pk=pk, coin_type__isnull=False)
    # Serialize first additions for this account, including repeated submissions.
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=request.user.pk)
        if not CoinSpecimen.objects.filter(issue=issue, owner=request.user).exists():
            CoinSpecimen.objects.create(issue=issue, owner=request.user)
    return redirect(reverse("coin_type", args=[issue.coin_type_id]) + f"#issue-{issue.pk}")


@login_required(login_url="users:login")
@require_http_methods(["GET", "POST"])
@never_cache
def issue_detail(request, pk):
    issue = get_object_or_404(
        CoinIssue.objects.select_related(ISSUE_PERIOD + "__country"),
        pk=pk, coin_type__isnull=False,
    )
    specimens = CoinSpecimen.objects.filter(issue=issue, owner=request.user)
    wishes = CoinIssueWish.objects.filter(issue=issue, owner=request.user)
    form = SpecimenForm()
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "wish":
            CoinIssueWish.objects.get_or_create(issue=issue, owner=request.user)
        elif action == "unwish":
            wishes.delete()
        elif action == "add":
            form = SpecimenForm(request.POST)
            if form.is_valid():
                specimen = form.save(commit=False)
                specimen.issue = issue
                specimen.owner = request.user
                specimen.save()
        else:
            return HttpResponseBadRequest()
        if not form.is_bound or not form.errors:
            return redirect("coin_collection_issue", pk=pk)
    return render(request, "coins/collection_issue.html", {
        "issue": issue, "specimens": specimens, "wanted": wishes.exists(), "form": form,
        "period": issue.coin_type.denomination.currency_system.period,
    })


@login_required(login_url="users:login")
@require_http_methods(["GET", "POST"])
@never_cache
def specimen_detail(request, pk):
    specimen = get_object_or_404(
        CoinSpecimen.objects.select_related("issue__coin_type"), pk=pk, owner=request.user,
    )
    form = SpecimenForm(instance=specimen)
    photo_errors = {}
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "remove":
            specimen.delete()
            return redirect("coin_collection_issue", pk=specimen.issue_id)
        if action == "save":
            form = SpecimenForm(request.POST, instance=specimen)
            if form.is_valid():
                form.save()
                return redirect("coin_collection_issue", pk=specimen.issue_id)
        elif action in {"upload_photo", "remove_photo"}:
            side = request.POST.get("side")
            if side not in CoinSpecimenPhoto.Side.values:
                return HttpResponseBadRequest()
            if action == "remove_photo":
                specimen.photos.filter(side=side).delete()
                return redirect(reverse("coin_collection_specimen", args=[pk]) + "#photos")

            photo_form = SpecimenPhotoForm(request.POST, request.FILES)
            if photo_form.is_valid():
                image, content_type = photo_form.cleaned_data["photo"]
                with transaction.atomic():
                    locked = get_object_or_404(
                        CoinSpecimen.objects.select_for_update(), pk=pk, owner=request.user,
                    )
                    locked.photos.update_or_create(
                        side=side, defaults={"image": image, "content_type": content_type},
                    )
                return redirect(reverse("coin_collection_specimen", args=[pk]) + "#photos")
            photo_errors[side] = photo_form.errors["photo"]
        else:
            return HttpResponseBadRequest()

    present = set(specimen.photos.values_list("side", flat=True))
    return render(request, "coins/collection_specimen.html", {
        "specimen": specimen,
        "form": form,
        "photo_count": len(present),
        "photo_slots": [
            {"side": side, "label": label, "present": side in present, "errors": photo_errors.get(side)}
            for side, label in CoinSpecimenPhoto.Side.choices
        ],
    })


@never_cache
@require_safe
def specimen_photo(request, pk, side):
    if not request.user.is_authenticated:
        return HttpResponseNotFound()
    photo = get_object_or_404(CoinSpecimenPhoto, specimen_id=pk, specimen__owner=request.user, side=side)
    response = HttpResponse(bytes(photo.image), content_type=photo.content_type)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    return response

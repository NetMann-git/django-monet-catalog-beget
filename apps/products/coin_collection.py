import csv
import re
from calendar import monthrange
from io import BytesIO
from urllib.parse import urlencode
from uuid import uuid4

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import TooManyFieldsSent
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Exists, F, FilteredRelation, OuterRef, Prefetch, Q, Sum
from django.db.models.functions import Coalesce, TruncMonth
from django.http import HttpResponse, HttpResponseBadRequest, HttpResponseForbidden, HttpResponseNotFound, QueryDict, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe
from PIL import Image

from .cache import CatalogCache
from .constants import AVAILABILITY_SOLD
from .coin_denominations import denomination_name_order
from .coin_periods import period_order
from .coin_photos import coin_face_cover
from . import helper_batches, helper_orders
from .models import CoinCollectionPreset, CoinIssue, CoinIssueWish, CoinSpecimen, CoinSpecimenExchange, CoinSpecimenPhoto, CoinType, Country, Period, Product

from .specimen_listing import can_list_specimen, create_specimen_listing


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


COLLECTION_QUERY_LENGTH = 100
COLLECTION_SCOPE_FIELDS = ("country", "period", "category", "denomination", "year")


class CollectionScopeFilters(forms.Form):
    q = forms.CharField(
        label="Поиск по коллекции", required=False, max_length=COLLECTION_QUERY_LENGTH,
        widget=forms.TextInput(attrs={
            "type": "search", "placeholder": "Название, номер, год или двор", "autocomplete": "off",
            "data-coin-query": True, "aria-controls": "collection-search-suggestions",
        }),
    )
    country = forms.ChoiceField(label="Страна", required=False)
    period = forms.ChoiceField(label="Период", required=False)
    category = forms.ChoiceField(label="Вид чекана", required=False)
    denomination = forms.ChoiceField(label="Номинал", required=False)
    year = forms.ChoiceField(label="Год выпуска", required=False)

    def set_choices(self, name, choices, default=""):
        self.fields[name].choices = choices
        if self.data.get(name) not in {str(value) for value, _ in choices}:
            self.data[name] = default
        return self.data[name]


class CollectionFilters(CollectionScopeFilters):
    mode = forms.ChoiceField(label="Учитывать", required=False)
    status = forms.ChoiceField(label="Статус", required=False)


class CollectionInventoryFilters(CollectionScopeFilters):
    duplicates = forms.BooleanField(label="Только дубли", required=False)


def storage_locations(specimens):
    return specimens.exclude(storage_location="").order_by("storage_location").values_list(
        "storage_location", flat=True,
    ).distinct()


class StorageLocationFilter(forms.Form):
    storage_location = forms.ChoiceField(label="Место хранения", required=False)

    def set_storage_locations(self, specimens, *, keep_selected=False):
        locations = list(storage_locations(specimens))
        selected = self.data.get("storage_location", "")
        if keep_selected and 0 < len(selected) <= 160 and selected not in locations:
            locations.append(selected)
        self.fields["storage_location"].choices = [
            ("", "Все места"), *((location, location) for location in locations),
        ]


class ActiveInventoryFilters(StorageLocationFilter, CollectionInventoryFilters):
    intent = forms.ChoiceField(
        label="Личная отметка", required=False,
        choices=[("", "Все"), *[(value, label) for value, label in CoinSpecimen.Intent.choices if value],
                 ("unmarked", CoinSpecimen.Intent.NONE.label)],
    )

    no_photo = forms.BooleanField(label="Без фото", required=False)
    no_condition = forms.BooleanField(label="Без сохранности", required=False)
    no_storage = forms.BooleanField(label="Без места хранения", required=False)

class CollectionPurchaseFilters(CollectionInventoryFilters):
    purchase_from = forms.DateField(
        label="Куплено с", required=False,
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )
    purchase_to = forms.DateField(
        label="Куплено по", required=False,
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )

    currency = forms.ChoiceField(label="Валюта покупки", required=False)
    undated = forms.BooleanField(label="Только без даты покупки", required=False)

    def clean(self):
        data = super().clean()
        start, end = data.get("purchase_from"), data.get("purchase_to")
        if start and end and start > end:
            self.add_error("purchase_to", "Укажите дату не раньше начала периода.")
        return data


def filter_collection_scope(issues, filters):
    countries = Country.objects.filter(
        periods__currency_systems__denominations__coin_types__issues__isnull=False,
    ).distinct().values_list("slug", "name")
    country = filters.set_choices("country", [("", "Все страны"), *countries])
    if country:
        issues = issues.filter(**{ISSUE_PERIOD + "__country__slug": country})

    period_ids = issues.order_by().values(ISSUE_PERIOD)
    periods = Period.objects.filter(pk__in=period_ids).select_related("country")
    period_choices = [
        (str(period.pk), " · ".join(filter(None, (
            "" if country else period.country.name, period.name, period.catalog_years,
        ))))
        for period in sorted(periods, key=period_order)
    ]
    period = filters.set_choices("period", [("", "Все периоды"), *period_choices])
    if period:
        issues = issues.filter(**{ISSUE_PERIOD: period})

    known_categories = set(issues.order_by().values_list("coin_type__category", flat=True).distinct())
    categories = [(value, label) for value, label in CoinType.Category.choices if value in known_categories]
    if "" in known_categories:
        categories.append(("uncategorized", "Без категории"))
    category = filters.set_choices("category", [("", "Все виды"), *categories])
    if category:
        issues = issues.filter(coin_type__category="" if category == "uncategorized" else category)

    issues = issues.alias(scope_denomination=Coalesce("coin_type__denomination__name", "denomination"))
    denominations = (
        issues.annotate(denomination_name=F("scope_denomination"))
        .exclude(denomination_name="")
        .order_by()
        .values_list("denomination_name", flat=True).distinct()
    )
    denomination = filters.set_choices("denomination", [
        ("", "Все номиналы"), *((name, name) for name in sorted(denominations, key=denomination_name_order)),
    ])
    if denomination:
        issues = issues.filter(scope_denomination=denomination)

    years = issues.filter(year__isnull=False).order_by("-year").values_list("year", flat=True).distinct()
    year = filters.set_choices("year", [("", "Все годы"), *((str(value), str(value)) for value in years)])
    if year:
        issues = issues.filter(year=year)

    return issues, known_categories


def collection_tab_query(params):
    return urlencode({
        name: params[name] for name in ("q", *COLLECTION_SCOPE_FIELDS) if params.get(name)
    })


def search_collection_issues(issues, params, *, match_release_year=False):
    query = params.get("q", "")[:COLLECTION_QUERY_LENGTH].strip()
    if not query:
        params.pop("q", None)
        return issues
    params["q"] = query
    terms = query.casefold().replace("ё", "е").replace("#", " ").split()
    if not terms:
        return issues.none()

    year_terms = {term for term in terms if match_release_year and len(term) == 4 and term.isdecimal()}
    numeric_terms = {
        term: re.compile(rf"(?<!\d){re.escape(term)}(?!\d)")
        for term in terms if match_release_year and term.isdecimal()
    }
    fields = issues.order_by().values_list(
        "pk", "year", "title", "denomination", "coin_type__title", "coin_type__denomination__name",
        "catalog_number", "coin_type__catalog_number", "mint", "variety",
    )
    matching = []
    for pk, year, title, denomination, type_title, type_denomination, issue_number, type_number, mint, variety in fields.iterator():
        texts = (title, denomination, type_title, type_denomination, issue_number, type_number, mint, variety)
        searchable = " ".join(text for text in texts if text).casefold().replace("ё", "е").replace("#", " ")
        compact_numbers = {
            "".join(number.casefold().replace("#", "").split())
            for number in (issue_number, type_number) if number
        }
        catalog_numbers = " ".join(number for number in (issue_number, type_number) if number)
        if any(term != str(year) and not numeric_terms[term].search(catalog_numbers) for term in year_terms):
            continue
        if all(
            term in year_terms or term == str(year) or term in compact_numbers
            or (numeric_terms[term].search(searchable) if term in numeric_terms else term in searchable)
            for term in terms
        ):
            matching.append(pk)
    return issues.filter(pk__in=matching)


class SpecimenForm(forms.ModelForm):
    def clean_purchase_currency(self):
        return self.cleaned_data["purchase_currency"].upper()

    class Meta:
        model = CoinSpecimen
        fields = ("condition", "finish", "purchase_date", "purchase_price", "purchase_currency", "source", "notes")
        widgets = {
            "purchase_currency": forms.TextInput(attrs={"placeholder": "RUB, EUR, USD", "autocapitalize": "characters"}),
            "purchase_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "notes": forms.Textarea(attrs={"rows": 4}),
        }


class SpecimenDetailForm(SpecimenForm):
    class Meta(SpecimenForm.Meta):
        fields = (*SpecimenForm.Meta.fields[:-1], "storage_location", "notes")
        widgets = {
            **SpecimenForm.Meta.widgets,
            "storage_location": forms.TextInput(attrs={
                "list": "specimen-storage-locations", "placeholder": "Альбом 2 · лист 5 · ячейка 8",
            }),
        }


class PurchaseEditForm(SpecimenForm):
    class Meta(SpecimenForm.Meta):
        fields = ("purchase_date", "purchase_price", "purchase_currency")


class WishPurchaseForm(SpecimenForm):
    purchase_token = forms.UUIDField(widget=forms.HiddenInput, initial=uuid4)
    remove_wish = forms.BooleanField(required=False, label="Снять отметку «Хочу»")

    class Meta(SpecimenForm.Meta):
        fields = ("purchase_date", "purchase_price", "purchase_currency", "condition", "notes")


@transaction.atomic
def record_wish_purchase(form, issue, owner):
    get_user_model().objects.select_for_update().get(pk=owner.pk)
    data = form.cleaned_data
    token = data["purchase_token"]
    existing = CoinSpecimen.objects.filter(purchase_request_id=token).first()
    if existing is not None:
        return existing.owner_id == owner.pk and existing.issue_id == issue.pk

    if not CoinIssueWish.objects.filter(issue=issue, owner=owner).exists():
        return False

    specimen, created = CoinSpecimen.objects.get_or_create(
        purchase_request_id=token,
        defaults={
            "issue": issue, "owner": owner,
            **{name: data[name] for name in WishPurchaseForm.Meta.fields},
        },
    )
    if created and data["remove_wish"]:
        CoinIssueWish.objects.filter(issue=issue, owner=owner).delete()
    return specimen.owner_id == owner.pk and specimen.issue_id == issue.pk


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
        return clean_specimen_photo(upload)


def clean_specimen_photo(upload):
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


class InventoryPhotoForm(forms.Form):
    specimen_id = forms.IntegerField(min_value=1, max_value=2**63 - 1)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for side, label in CoinSpecimenPhoto.Side.choices:
            self.fields[side] = forms.FileField(label=label, required=False)

    def clean(self):
        data = super().clean()
        has_photo = False
        for side in CoinSpecimenPhoto.Side.values:
            if upload := data.get(side):
                has_photo = True
                try:
                    data[side] = clean_specimen_photo(upload)
                except forms.ValidationError as error:
                    self.add_error(side, error)
        if not has_photo and not self.errors:
            raise forms.ValidationError("Выберите хотя бы одну фотографию.")
        return data


class SpecimenSaleForm(forms.ModelForm):
    class Meta:
        model = CoinSpecimen
        fields = ("sold_on", "sale_price", "sale_currency")
        widgets = {
            "sold_on": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "sale_currency": forms.TextInput(attrs={"placeholder": "RUB, EUR, USD", "autocapitalize": "characters"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.required = True

    def clean_sold_on(self):
        sold_on = self.cleaned_data["sold_on"]
        if sold_on > timezone.localdate():
            raise forms.ValidationError("Дата продажи не может быть в будущем.")
        return sold_on

    def clean_sale_currency(self):
        return self.cleaned_data["sale_currency"].upper()


@transaction.atomic
def record_specimen_sale(owner, pk, data):
    get_user_model().objects.select_for_update().get(pk=owner.pk)
    specimen = get_object_or_404(CoinSpecimen.objects.select_for_update(), pk=pk, owner=owner)
    if specimen.sold_on or specimen.exchanged_on or specimen.cancelled_receipt:
        return False
    specimen.sold_on = data["sold_on"]
    specimen.sale_price = data["sale_price"]
    specimen.sale_currency = data["sale_currency"]
    specimen.save(update_fields=["sold_on", "sale_price", "sale_currency", "updated_at"])

    listing = Product.objects.select_for_update().filter(source_specimen=specimen).first()
    if listing and listing.availability_status != AVAILABILITY_SOLD:
        listing.availability_status = AVAILABILITY_SOLD
        listing.save(update_fields=["availability_status"])
        transaction.on_commit(CatalogCache.clear_catalog)
    return True


@transaction.atomic
def revise_specimen_sale(owner, pk, revision, sale_data):
    get_user_model().objects.select_for_update().get(pk=owner.pk)
    specimen = get_object_or_404(CoinSpecimen.objects.select_for_update(), pk=pk, owner=owner)
    if not specimen.sold_on or specimen.updated_at.isoformat() != revision:
        return False

    specimen.sold_on = sale_data["sold_on"] if sale_data else None
    specimen.sale_price = sale_data["sale_price"] if sale_data else None
    specimen.sale_currency = sale_data["sale_currency"] if sale_data else ""
    specimen.save(update_fields=["sold_on", "sale_price", "sale_currency", "updated_at"])
    return True


def with_collection_status(issues, owner):
    return issues.annotate(
        owned_count=Count("specimens", filter=Q(specimens__owner=owner, specimens__sold_on__isnull=True, specimens__exchanged_on__isnull=True, specimens__cancelled_receipt=False)),
        wanted=Exists(CoinIssueWish.objects.filter(owner=owner, issue_id=OuterRef("pk"))),
    )


def attach_specimen_previews(specimens):
    photo_sides = {}
    for specimen_id, side in CoinSpecimenPhoto.objects.filter(
        specimen_id__in=[specimen.pk for specimen in specimens],
    ).values_list("specimen_id", "side"):
        photo_sides.setdefault(specimen_id, set()).add(side)
    for specimen in specimens:
        specimen.preview_sides = [
            (side, label) for side, label in CoinSpecimenPhoto.Side.choices if side in photo_sides.get(specimen.pk, ())
        ]
        specimen.preview_side = specimen.preview_sides[0][0] if specimen.preview_sides else None


def with_specimen_controls(issues, owner):
    return with_collection_status(issues, owner).prefetch_related(Prefetch(
        "specimens", queryset=CoinSpecimen.objects.filter(owner=owner, sold_on__isnull=True, exchanged_on__isnull=True, cancelled_receipt=False, incoming_exchange__isnull=True).only(
            "issue_id", "condition", "finish", "purchase_date",
        ).order_by("pk"),
        to_attr="removable_specimens",
    ))


def attach_type_collection(issues, owner):
    groups = collection_groups(issues, "issues")
    helper_orders.attach(groups, owner)
    attach_specimen_previews([entry for issue in issues for entry in issue.removable_specimens])
    for group in groups:
        issue = group["issue"]
        group["removable_specimens"] = issue.removable_specimens
        issue.collection_group = group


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


class CollectionAction(forms.Form):
    issue = forms.IntegerField(min_value=1, max_value=2**63 - 1)
    action = forms.ChoiceField(choices=[("add", "Добавить"), ("wish", "Хочу"), ("unwish", "Снять отметку")])


class RemoveSpecimenForm(forms.Form):
    specimen_id = forms.IntegerField(min_value=1, max_value=2**63 - 1)


@transaction.atomic
def remove_specimen(request, specimens):
    form = RemoveSpecimenForm(request.POST)
    if not form.is_valid():
        return HttpResponseBadRequest()
    specimen = get_object_or_404(
        specimens.select_related(None).select_for_update(),
        pk=form.cleaned_data["specimen_id"], owner=request.user, sold_on__isnull=True,
    )
    if specimen.exchanged_on or specimen.cancelled_receipt or hasattr(specimen, "incoming_exchange"):
        return HttpResponseBadRequest("Экземпляр связан с обменом.")
    specimen.delete()
    return None


class ChecklistAction(CollectionAction):
    expected_count = forms.IntegerField(min_value=0, max_value=2**63 - 1, required=False)


class WishCollectionAction(CollectionAction):
    action = forms.ChoiceField(choices=[("add", "Добавить"), ("unwish", "Снять отметку"), ("purchase", "Записать покупку")])


def add_first_specimen(issue, owner):
    return add_specimen_at_count(issue, owner, 0)


def add_specimen_at_count(issue, owner, expected_count):
    # Repeating the same submission must not create another copy.
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=owner.pk)
        if CoinSpecimen.objects.filter(issue=issue, owner=owner, sold_on__isnull=True, exchanged_on__isnull=True, cancelled_receipt=False).count() == expected_count:
            return CoinSpecimen.objects.create(issue=issue, owner=owner)
        return None


def set_issue_wish(issue, owner, wanted):
    if wanted:
        CoinIssueWish.objects.get_or_create(issue=issue, owner=owner)
    else:
        CoinIssueWish.objects.filter(issue=issue, owner=owner).delete()


def collection_suggestions_requested(request):
    return request.method == "GET" and request.headers.get("X-Catalog-Mode") == "suggest"


def collection_suggestions_ready(params):
    query = params.get("q", "").strip()
    return bool(query) and (query[0].isdecimal() or len(query) >= 2)


def attach_collection_covers(rows):
    page_types = CoinType.objects.filter(
        pk__in={group["issue"].coin_type_id for group in rows},
    ).select_related("denomination__currency_system").only(
        "catalog_number", "catalog_photos", "obverse_image", "reverse_image", "edge_image",
        "denomination__slug", "denomination__currency_system__slug",
    ).in_bulk()
    covers = {}
    for group in rows:
        issue = group["issue"]
        period = issue.coin_type.denomination.currency_system.period
        group["period"] = period
        if issue.coin_type_id not in covers:
            coin = page_types.get(issue.coin_type_id)
            covers[issue.coin_type_id] = coin_face_cover(coin, period) if coin else []
        group["photos"] = covers[issue.coin_type_id]


@login_required(login_url="users:login")
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def index(request):
    params = request.GET.copy()
    suggest = collection_suggestions_requested(request)
    if suggest and not collection_suggestions_ready(params):
        return HttpResponse()
    quick_entry = params.get("entry") == "1"
    if quick_entry:
        params.pop("status", None)
        params["mode"] = "issues"
    added_specimen = None
    updated = request.method == "POST"
    fragment = updated and request.headers.get("X-Collection-Fragment") == "1"
    if updated:
        action = request.POST.get("action")
        if action == "remove_specimen":
            error = remove_specimen(request, CoinSpecimen.objects.filter(issue__coin_type__isnull=False))
            if error is not None:
                return error
            if not fragment:
                messages.success(request, "Экземпляр удалён.")
        else:
            action_form = ChecklistAction(request.POST)
            if not action_form.is_valid():
                return HttpResponseBadRequest()
            issue = get_object_or_404(CoinIssue, pk=action_form.cleaned_data["issue"], coin_type__isnull=False)
            action = action_form.cleaned_data["action"]
            if action == "add":
                expected_count = action_form.cleaned_data["expected_count"] or 0
                added_specimen = add_specimen_at_count(issue, request.user, expected_count)
                if not fragment:
                    if added_specimen:
                        messages.success(request, "Экземпляр добавлен.")
                    else:
                        messages.info(request, "Число экземпляров уже изменилось. Проверьте строку выпуска.")
            else:
                set_issue_wish(issue, request.user, wanted=action == "wish")
        if not fragment:
            params["keep_status"] = "1"
            return redirect(reverse("coin_collection") + "?" + params.urlencode())

    filters = CollectionFilters(params)
    issues, known_categories = filter_collection_scope(
        CoinIssue.objects.filter(coin_type__isnull=False), filters,
    )

    issues = search_collection_issues(issues, params, match_release_year=quick_entry)
    mode = filters.set_choices("mode", MODES if known_categories else MODES[:1], default="issues")
    if quick_entry and not params.get("q"):
        issues = issues.none()
    if quick_entry and not suggest and params.get("release"):
        try:
            release = forms.IntegerField(min_value=1, max_value=2**63 - 1).clean(params["release"])
        except forms.ValidationError:
            return HttpResponseBadRequest()
        issues = issues.filter(pk=release)
    issues = with_collection_status(issues, request.user).select_related(
        ISSUE_PERIOD + "__country",
    ).only(
        "year", "mint", "variety", "catalog_number", "coin_type__title", "coin_type__catalog_number", "coin_type__issue_range",
        ISSUE_PERIOD + "__name", ISSUE_PERIOD + "__slug",
        ISSUE_PERIOD + "__country__name", ISSUE_PERIOD + "__country__slug",
    ).order_by(F("year").desc(nulls_last=True), "coin_type__title", "mint", "variety", "pk")
    groups = collection_groups(issues.iterator(), mode)

    status_matches = {
        "owned": lambda group: group["owned_count"] > 0,
        "missing": lambda group: group["owned_count"] == 0,
        "wanted": lambda group: group["wanted"],
        "duplicates": lambda group: group["duplicates"],
    }
    retained_status = params.get("status") if updated or params.get("q") or params.get("keep_status") == "1" else None
    statuses = [
        (value, label) for value, label in STATUSES
        if value == retained_status or any(map(status_matches[value], groups))
    ]
    status = filters.set_choices("status", [("", "Все статусы"), *statuses])
    visible = list(filter(status_matches[status], groups)) if status else groups
    if suggest:
        rows = visible[:8]
        attach_collection_covers(rows)
        suggestion_query = ""
        if quick_entry:
            suggestion_query = urlencode({
                name: params[name] for name in ("entry", "q", *COLLECTION_SCOPE_FIELDS) if params.get(name)
            })
        return render(request, "coins/_collection_suggestions.html", {
            "rows": rows, "entry_suggestion_query": suggestion_query,
        })
    page = Paginator(visible, 40).get_page(request.GET.get("page"))
    helper_orders.attach(page, request.user)
    attach_collection_covers(page)
    specimens_by_issue = {}
    release_ids = {issue.pk for group in page for issue in group["issues"] if issue.owned_count}
    if release_ids:
        for specimen in CoinSpecimen.objects.filter(
            owner=request.user, issue_id__in=release_ids, sold_on__isnull=True,
            exchanged_on__isnull=True, cancelled_receipt=False, incoming_exchange__isnull=True,
        ).select_related("issue__coin_type").order_by("issue_id", "pk"):
            specimens_by_issue.setdefault(specimen.issue_id, []).append(specimen)
    attach_specimen_previews([specimen for entries in specimens_by_issue.values() for specimen in entries])
    for group in page:
        group["removable_specimens"] = [
            specimen for issue in group["issues"] for specimen in specimens_by_issue.get(issue.pk, ())
        ]
    query = params.copy()
    query.pop("page", None)
    template = "coins/_collection_checklist.html" if fragment else "coins/collection.html"
    response = render(request, template, {
        "filters": filters, "page": page, "mode": mode, "query": query.urlencode(), "tab_query": collection_tab_query(params),
        "total": len(groups),
        "owned": sum(group["owned_count"] > 0 for group in groups),
        "specimens": sum(group["owned_count"] for group in groups),
        "quick_entry": quick_entry,
        "entry_scope": urlencode({
            name: params[name] for name in COLLECTION_SCOPE_FIELDS if params.get(name)
        }),
        "has_entry_query": bool(params.get("q")),
        "added_specimen": added_specimen,
    })
    if fragment:
        response.headers["X-Collection-Fragment"] = "1"
        if action == "add" and not added_specimen:
            response.headers["X-Collection-Count-Changed"] = "1"
    return response



@login_required(login_url="users:login")
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def wishes(request):
    params = request.GET.copy()
    suggest = collection_suggestions_requested(request)
    if suggest and not collection_suggestions_ready(params):
        return HttpResponse()
    fragment = request.method == "POST" and request.headers.get("X-Collection-Fragment") == "1"
    issues = CoinIssue.objects.filter(coin_type__isnull=False)
    invalid_purchase = None
    if request.method == "POST":
        if request.POST.get("action") == "helper_goals":
            return helper_batches.submit(request, "goals")
        if request.POST.get("action") == "helper_goal":
            return helper_orders.set_goal(request)
        form = WishCollectionAction(request.POST)
        if not form.is_valid():
            return HttpResponseBadRequest()
        issue = get_object_or_404(issues, pk=form.cleaned_data["issue"])
        action = form.cleaned_data["action"]
        if action == "purchase":
            purchase_form = WishPurchaseForm(request.POST, auto_id=f"purchase-{issue.pk}-%s")
            if purchase_form.is_valid():
                if not record_wish_purchase(purchase_form, issue, request.user):
                    return HttpResponseNotFound()
            else:
                invalid_purchase = (issue.pk, purchase_form)
        elif action == "add":
            if not CoinIssueWish.objects.filter(issue=issue, owner=request.user).exists():
                return HttpResponseNotFound()
            add_first_specimen(issue, request.user)
        else:
            set_issue_wish(issue, request.user, wanted=False)
        if not fragment and not invalid_purchase:
            return redirect(reverse("coin_collection_wishes") + "?" + params.urlencode())

    filters = CollectionScopeFilters(params)
    issues, _ = filter_collection_scope(issues, filters)
    issues = issues.filter(Exists(CoinIssueWish.objects.filter(issue_id=OuterRef("pk"), owner=request.user)))
    issues = search_collection_issues(issues, params)
    issues = with_collection_status(issues, request.user).select_related(
        ISSUE_PERIOD + "__country",
    ).only(
        "year", "mint", "variety", "catalog_number", "coin_type__title", "coin_type__catalog_number", ISSUE_PERIOD + "__name", ISSUE_PERIOD + "__slug",
        ISSUE_PERIOD + "__country__name", ISSUE_PERIOD + "__country__slug",
    ).order_by(F("year").desc(nulls_last=True), "coin_type__title", "mint", "variety", "pk")
    if suggest:
        rows = [{"issue": issue} for issue in issues[:8]]
        attach_collection_covers(rows)
        return render(request, "coins/_collection_suggestions.html", {"rows": rows})
    page = Paginator(issues, 40).get_page(params.get("page"))
    rows = [{"issue": issue} for issue in page]
    helper_orders.attach(rows, request.user)
    for row in rows:
        issue_pk = row["issue"].pk
        row["purchase_form"] = (
            invalid_purchase[1] if invalid_purchase and invalid_purchase[0] == issue_pk
            else WishPurchaseForm(auto_id=f"purchase-{issue_pk}-%s")
        )
    attach_collection_covers(rows)
    params.pop("page", None)
    template = "coins/_collection_wishes.html" if fragment else "coins/collection_wishes.html"
    response = render(request, template, {
        "priorities": CoinIssueWish.Priority.choices,
        "batch": helper_batches.wish_snapshot(request.user, rows),
        "filters": filters, "page": page, "rows": rows, "query": params.urlencode(), "wishes_tab": True,
        "tab_query": collection_tab_query(params),
    }, status=422 if invalid_purchase else 200)
    if fragment:
        response.headers["X-Collection-Fragment"] = "1"
    return response


@login_required(login_url="users:login")
@require_safe
@never_cache
def summary(request):
    periods = (
        CoinIssue.objects.filter(coin_type__isnull=False)
        .annotate(owner_specimens=FilteredRelation("specimens", condition=Q(specimens__owner=request.user, specimens__sold_on__isnull=True, specimens__exchanged_on__isnull=True, specimens__cancelled_receipt=False)))
        .values(
            country_slug=F(ISSUE_PERIOD + "__country__slug"),
            country_name=F(ISSUE_PERIOD + "__country__name"),
            period_id=F(ISSUE_PERIOD),
            period_name=F(ISSUE_PERIOD + "__name"),
            period_years=F(ISSUE_PERIOD + "__catalog_years"),
        )
        .annotate(
            total=Count("pk", distinct=True),
            owned=Count("pk", distinct=True, filter=Q(owner_specimens__isnull=False)),
            specimens=Count("owner_specimens"),
        )
        .order_by("country_name", "country_slug", "period_name", "period_id")
    )

    countries = {}
    totals = {"total": 0, "owned": 0, "specimens": 0}
    for period in periods.iterator():
        country = countries.setdefault(period["country_slug"], {
            "slug": period["country_slug"], "name": period["country_name"], "periods": [],
            **dict.fromkeys(totals, 0),
        })
        country["periods"].append(period)
        for key in totals:
            country[key] += period[key]
            totals[key] += period[key]

    return render(request, "coins/collection_summary.html", {
        "countries": sorted(countries.values(), key=lambda country: not country["owned"]),
        "totals": totals, "summary_tab": True,
    })


def inventory_selection(params, owner):
    purchases = params.get("view") == "purchases"
    sales = params.get("view") == "sales"
    if purchases:
        filters = CollectionPurchaseFilters(params)
    elif sales:
        filters = CollectionInventoryFilters(params)
    else:
        filters = ActiveInventoryFilters(params)
    issues, _ = filter_collection_scope(CoinIssue.objects.all(), filters)
    owned = CoinSpecimen.objects.filter(owner=owner, cancelled_receipt=False)
    if not purchases:
        owned = owned.filter(sold_on__isnull=not sales)
        if not sales:
            owned = owned.filter(exchanged_on__isnull=True)
    if not purchases and not sales:
        filters.set_storage_locations(owned, keep_selected=True)
    if params.get("q", "").strip():
        issues = issues.filter(Exists(owned.filter(issue_id=OuterRef("pk"))))
    issues = search_collection_issues(issues, params)
    specimens = owned.filter(issue_id__in=issues.order_by().values("pk"))
    if purchases:
        currencies = owned.filter(purchase_price__isnull=False).exclude(purchase_currency="").order_by(
            "purchase_currency",
        ).values_list("purchase_currency", flat=True).distinct()
        codes = set(currencies)
        selected_currency = params.get("currency", "")
        if re.fullmatch(r"[A-Z]{3}", selected_currency):
            codes.add(selected_currency)
        filters.fields["currency"].choices = [
            ("", "Все валюты"),
            *((code, code) for code in sorted(codes)),
            ("unknown", "Цена есть, валюта не указана"),
        ]
    if not filters.is_valid():
        return filters, specimens.none()
    if filters.cleaned_data["duplicates"]:
        duplicate_issues = (
            owned.order_by().values("issue_id").annotate(total=Count("pk"))
            .filter(total__gt=1).values("issue_id")
        )
        specimens = specimens.filter(issue_id__in=duplicate_issues)

    if intent := filters.cleaned_data.get("intent"):
        specimens = specimens.filter(intent="" if intent == "unmarked" else intent)

    if location := filters.cleaned_data.get("storage_location"):
        specimens = specimens.filter(storage_location=location)

    if filters.cleaned_data.get("no_photo"):
        specimens = specimens.filter(~Exists(CoinSpecimenPhoto.objects.filter(specimen_id=OuterRef("pk"))))
    if filters.cleaned_data.get("no_condition"):
        specimens = specimens.filter(condition="")
    if filters.cleaned_data.get("no_storage"):
        specimens = specimens.filter(storage_location="")

    specimens = specimens.select_related("issue__" + ISSUE_PERIOD + "__country", "incoming_exchange")
    if purchases:
        specimens = specimens.filter(
            Q(purchase_request_id__isnull=False) | Q(purchase_date__isnull=False) | Q(purchase_price__isnull=False)
        )
        if start := filters.cleaned_data["purchase_from"]:
            specimens = specimens.filter(purchase_date__gte=start)
        if end := filters.cleaned_data["purchase_to"]:
            specimens = specimens.filter(purchase_date__lte=end)
        if filters.cleaned_data["undated"]:
            specimens = specimens.filter(purchase_date__isnull=True)
        if currency := filters.cleaned_data["currency"]:
            specimens = specimens.filter(
                purchase_price__isnull=False,
                purchase_currency="" if currency == "unknown" else currency,
            )
        specimens = specimens.order_by(F("purchase_date").desc(nulls_last=True), "-pk")
    elif params.get("view") == "sales":
        specimens = specimens.order_by("-sold_on", "-pk")
    else:
        specimens = specimens.order_by("-pk")
    return filters, specimens


def monthly_purchase_spending(specimens, params, filters):
    rows = (
        specimens.filter(purchase_date__isnull=False, purchase_price__isnull=False)
        .exclude(purchase_currency="")
        .annotate(month=TruncMonth("purchase_date"))
        .values("month", "purchase_currency")
        .annotate(amount=Sum("purchase_price"), count=Count("pk"))
        .order_by("-month", "purchase_currency")
    )
    start = filters.cleaned_data.get("purchase_from")
    end = filters.cleaned_data.get("purchase_to")
    query = params.copy()
    result = []
    for row in rows:
        month = row["month"]
        month_end = month.replace(day=monthrange(month.year, month.month)[1])
        query["purchase_from"] = max(month, start or month).isoformat()
        query["purchase_to"] = min(month_end, end or month_end).isoformat()
        query["currency"] = row["purchase_currency"]
        row["query"] = query.urlencode()
        result.append(row)
    return result


INVENTORY_PAGE_SIZE = 40


class BulkPurchaseCurrencyForm(forms.Form):
    purchase_currency = forms.RegexField(
        label="Код валюты", regex=r"\A[A-Za-z]{3}\Z", max_length=3, strip=True,
        widget=forms.TextInput(attrs={"placeholder": "RUB, EUR, USD", "autocapitalize": "characters"}),
        error_messages={"invalid": "Введите трёхбуквенный код валюты, например RUB или EUR."},
    )


class BulkSpecimenForm(forms.Form):
    storage_location = forms.CharField(
        label="Место хранения", max_length=160, required=False,
        widget=forms.TextInput(attrs={"list": "bulk-storage-locations"}),
    )
    intent = forms.ChoiceField(
        label="Личная отметка", required=False,
        choices=[("", "Выберите отметку"), *[(value, label) for value, label in CoinSpecimen.Intent.choices if value]],
    )
    specimen = forms.MultipleChoiceField(
        error_messages={"required": "Выберите экземпляры.", "invalid_choice": "Проверьте выбор на текущей странице."},
    )

    def clean(self):
        data = super().clean()
        field = self.data.get("action")
        if field in self.fields and field in data and not data[field]:
            self.add_error(field, "Укажите значение для выбранного действия.")
        return data


@transaction.atomic
def update_bulk_specimens(owner, specimens, page_number, form):
    get_user_model().objects.select_for_update().get(pk=owner.pk)
    page = Paginator(specimens, INVENTORY_PAGE_SIZE).get_page(page_number)
    form.fields["specimen"].choices = [(str(entry.pk), str(entry.pk)) for entry in page]
    if not form.is_valid():
        return None

    selected = form.cleaned_data["specimen"]
    eligible = CoinSpecimen.objects.filter(
        owner=owner, pk__in=selected, sold_on__isnull=True, exchanged_on__isnull=True, cancelled_receipt=False,
    )
    locked = list(eligible.order_by("pk").select_for_update().values_list("pk", flat=True))
    if len(locked) != len(set(selected)):
        form.add_error("specimen", "Список изменился. Проверьте выбранные экземпляры.")
        return None
    field = form.data["action"]
    return eligible.update(**{field: form.cleaned_data[field], "updated_at": timezone.now()})


@login_required(login_url="users:login")
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def inventory(request):
    params = request.GET.copy()
    suggest = collection_suggestions_requested(request)
    if suggest and not collection_suggestions_ready(params):
        return HttpResponse()
    filters, specimens = inventory_selection(params, request.user)
    bulk_enabled = params.get("view") == "purchases" and params.get("currency") == "unknown"
    bulk_form = BulkPurchaseCurrencyForm() if bulk_enabled else None
    selected_ids = set()
    bulk_error = ""
    edit_form = None
    editing_id = None
    purchases = params.get("view") == "purchases"
    sales = params.get("view") == "sales"
    photo_form = None
    photo_specimen_id = None
    upload_photos = request.POST.get("action") == "upload_specimen_photos"
    if upload_photos:
        if purchases or sales or not filters.is_valid():
            return HttpResponseBadRequest()
        photo_form = InventoryPhotoForm(request.POST, request.FILES)
        valid_photos = photo_form.is_valid()
        photo_specimen_id = photo_form.cleaned_data.get("specimen_id")
        if photo_specimen_id is None:
            return HttpResponseBadRequest()
        scoped = specimens.select_related(None)
        if valid_photos:
            with transaction.atomic():
                specimen = get_object_or_404(scoped.select_for_update(), pk=photo_specimen_id)
                count = 0
                for side in CoinSpecimenPhoto.Side.values:
                    if photo := photo_form.cleaned_data.get(side):
                        image, content_type = photo
                        specimen.photos.update_or_create(side=side, defaults={"image": image, "content_type": content_type})
                        count += 1
            messages.success(request, f"Фото сохранено: {count}.")
            return redirect(reverse("coin_collection_inventory") + "?" + params.urlencode())
        get_object_or_404(scoped, pk=photo_specimen_id)
    bulk_specimen_form = BulkSpecimenForm(auto_id="bulk-%s") if not purchases and not sales else None
    bulk_specimen_selected = set()
    bulk_specimen_action = request.POST.get("action") in {"storage_location", "intent"}
    if bulk_specimen_action:
        if not bulk_specimen_form or not filters.is_valid():
            return HttpResponseBadRequest()
        bulk_specimen_form = BulkSpecimenForm(request.POST, auto_id="bulk-%s")
        updated = update_bulk_specimens(request.user, specimens, params.get("page"), bulk_specimen_form)
        if updated is not None:
            messages.success(request, f"Обновлено экземпляров: {updated}.")
            return redirect(reverse("coin_collection_inventory") + "?" + params.urlencode())
        bulk_specimen_selected = {
            int(value) for value, _ in bulk_specimen_form.fields["specimen"].choices
            if value in request.POST.getlist("specimen")
        }
    if sales and request.method == "POST":
        return HttpResponseBadRequest()
    if request.method == "POST" and request.POST.get("action") == "remove_specimen":
        error = remove_specimen(request, specimens)
        if error is not None:
            return error
        messages.success(request, "Экземпляр удалён.")
        return redirect(reverse("coin_collection_inventory") + "?" + params.urlencode())
    if request.method == "POST" and request.POST.get("action") == "edit_purchase":
        if not purchases or suggest or not filters.is_valid():
            return HttpResponseBadRequest()
        try:
            editing_id = forms.IntegerField(min_value=1, max_value=2**63 - 1).clean(request.POST.get("purchase_id"))
        except forms.ValidationError:
            return HttpResponseBadRequest()
        specimen = get_object_or_404(specimens, pk=editing_id)
        edit_form = PurchaseEditForm(request.POST, instance=specimen, auto_id=f"purchase-{editing_id}-%s")
        if edit_form.is_valid():
            changed_fields = [
                field for field in edit_form.fields if edit_form.cleaned_data[field] != edit_form.initial[field]
            ]
            if changed_fields:
                specimen.save(update_fields=[*changed_fields, "updated_at"])
            messages.success(request, "Данные покупки сохранены.")
            return redirect(reverse("coin_collection_inventory") + "?" + params.urlencode())
    elif request.method == "POST" and not (bulk_specimen_action or upload_photos):
        if not bulk_enabled or not filters.is_valid():
            return HttpResponseBadRequest()
        bulk_form = BulkPurchaseCurrencyForm(request.POST)
        submitted = request.POST.getlist("specimen")
        id_field = forms.IntegerField(min_value=1, max_value=2**63 - 1)
        if not submitted or len(submitted) > INVENTORY_PAGE_SIZE:
            bulk_error = "Отметьте записи на текущей странице."
        else:
            try:
                selected_ids = {id_field.clean(value) for value in submitted}
            except forms.ValidationError:
                bulk_error = "Проверьте выбранные записи."
        if bulk_form.is_valid() and not bulk_error:
            eligible_ids = list(specimens.filter(pk__in=selected_ids).values_list("pk", flat=True))
            updated = CoinSpecimen.objects.filter(
                owner=request.user, pk__in=eligible_ids, purchase_price__isnull=False, purchase_currency="",
            ).update(purchase_currency=bulk_form.cleaned_data["purchase_currency"].upper())
            if updated:
                messages.success(request, f"Валюта указана. Обновлено записей: {updated}.")
            else:
                messages.info(request, "Записи уже обновлены или не входят в текущую выборку.")
            return redirect(reverse("coin_collection_inventory") + "?" + params.urlencode())

    page = list(specimens[:8]) if suggest else Paginator(specimens, INVENTORY_PAGE_SIZE).get_page(params.get("page"))
    params.pop("page", None)
    attach_specimen_previews(page)
    for specimen in page:
        if purchases and not suggest:
            specimen.purchase_edit_form = edit_form if specimen.pk == editing_id else PurchaseEditForm(
                instance=specimen, auto_id=f"purchase-{specimen.pk}-%s",
            )

    if suggest:
        rows = [{"issue": specimen.issue, "specimen": specimen} for specimen in page]
        attach_collection_covers([
            row for row in rows if row["issue"].coin_type_id and not row["specimen"].preview_side
        ])
        return render(request, "coins/_collection_suggestions.html", {"rows": rows})

    mode_query = params.copy()
    for field in (
        "view", "purchase_from", "purchase_to", "currency", "undated", "intent", "storage_location",
        "no_photo", "no_condition", "no_storage",
    ):
        mode_query.pop(field, None)
    all_currency_params = params.copy()
    all_currency_params.pop("currency", None)
    spending_by_currency = []
    unknown_currency_count = 0
    unknown_currency_query = ""
    if purchases:
        spending = (
            specimens.filter(purchase_price__isnull=False)
            .values("purchase_currency")
            .annotate(amount=Sum("purchase_price"), count=Count("pk"))
            .order_by("purchase_currency")
        )
        drilldown = params.copy()
        for row in spending:
            code = row["purchase_currency"]
            drilldown["currency"] = code or "unknown"
            if code:
                row["query"] = drilldown.urlencode()
                spending_by_currency.append(row)
            else:
                unknown_currency_count = row["count"]
                unknown_currency_query = drilldown.urlencode()
    undated_query = params.copy()
    undated_query["undated"] = "on"
    return render(request, "coins/collection_inventory.html", {
        "filters": filters, "page": page, "query": params.urlencode(), "inventory_tab": True,
        "tab_query": collection_tab_query(params), "purchases": purchases, "sales": sales,
        "spending_by_currency": spending_by_currency, "unknown_currency_count": unknown_currency_count,
        "mode_query": mode_query.urlencode(), "unknown_currency_query": unknown_currency_query,
        "photo_sides": CoinSpecimenPhoto.Side.choices,
        "photo_form": photo_form,
        "photo_specimen_id": photo_specimen_id,
        "bulk_specimen_form": bulk_specimen_form,
        "bulk_specimen_selected": bulk_specimen_selected,
        "bulk_storage_locations": storage_locations(CoinSpecimen.objects.filter(owner=request.user)) if bulk_specimen_form else (),
        "bulk_form": bulk_form, "bulk_error": bulk_error, "selected_ids": selected_ids,
        "all_currency_query": all_currency_params.urlencode(),
        "monthly_spending": monthly_purchase_spending(specimens, params, filters) if purchases else [],
        "undated_count": specimens.filter(purchase_date__isnull=True).count() if purchases else 0,
        "undated_query": undated_query.urlencode(),
    }, status=422 if request.method == "POST" else 200)


class CsvBuffer:
    def write(self, value):
        return value


def csv_cell(value):
    if isinstance(value, str) and (
        value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠"))
    ):
        return "'" + value
    return value


def inventory_csv_rows(specimens):
    writer = csv.writer(CsvBuffer(), delimiter=";")
    yield "\ufeff"
    yield writer.writerow([
        "ID экземпляра", "Монета", "Страна", "Период", "Вид чекана", "Каталожный номер",
        "Год", "Монетный двор", "Разновидность", "Сохранность", "Качество чеканки",
        "Цена покупки", "Валюта покупки", "Дата покупки", "Оценочная стоимость", "Источник", "Заметки",
    ])
    for specimen in specimens.iterator(chunk_size=500):
        issue = specimen.issue
        coin = issue.coin_type
        period = coin.denomination.currency_system.period if coin else None
        values = (
            specimen.pk, (coin.title if coin else issue.title),
            (period.country.name if period else issue.issuer), (period.name if period else ""),
            (coin.get_category_display() if coin else ""), issue.catalog_number or (coin.catalog_number if coin else ""),
            issue.year, issue.mint, issue.variety, specimen.get_condition_display(),
            specimen.get_finish_display(),
            format(specimen.purchase_price, ".2f").replace(".", ",") if specimen.purchase_price is not None else "",
            specimen.purchase_currency, specimen.purchase_date,
            format(specimen.estimated_value, ".2f").replace(".", ",") if specimen.estimated_value is not None else "",
            specimen.source, specimen.notes,
        )
        yield writer.writerow(map(csv_cell, values))


@login_required(login_url="users:login")
@require_safe
@never_cache
def inventory_export(request):
    _, specimens = inventory_selection(request.GET.copy(), request.user)
    return StreamingHttpResponse(
        inventory_csv_rows(specimens),
        content_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="mooneta-specimens.csv"'},
    )


@login_required(login_url="users:login")
@require_POST
@never_cache
def quick_add(request, pk):
    issue = get_object_or_404(CoinIssue, pk=pk, coin_type__isnull=False)
    return update_type_collection(request, issue)


@login_required(login_url="users:login")
@require_POST
@never_cache
def type_collection_action(request, type_id):
    try:
        issue_id = CollectionAction.base_fields["issue"].clean(request.POST.get("issue"))
    except forms.ValidationError:
        return HttpResponseBadRequest()
    issue = get_object_or_404(CoinIssue, pk=issue_id, coin_type_id=type_id)
    return update_type_collection(request, issue)


def update_type_collection(request, issue):
    fragment = (
        request.POST.get("response") == "collection_controls"
        or request.headers.get("X-Collection-Fragment") == "type"
    )
    collection_notice = ""
    added = None
    action = request.POST.get("action", "add")
    if action in ("wish", "unwish"):
        set_issue_wish(issue, request.user, wanted=action == "wish")
    elif action == "remove_specimen":
        form = RemoveSpecimenForm(request.POST)
        if not form.is_valid():
            return HttpResponseBadRequest()
        with transaction.atomic():
            specimen = issue.specimens.select_for_update().filter(
                owner=request.user, pk=form.cleaned_data["specimen_id"], sold_on__isnull=True,
            ).first()
            deleted = bool(specimen and not specimen.exchanged_on and not specimen.cancelled_receipt and not hasattr(specimen, "incoming_exchange"))
            if deleted:
                specimen.delete()
        if not deleted:
            if not fragment:
                return HttpResponseNotFound()
            collection_notice = "Выбранного экземпляра уже нет в этой строке. Счётчик обновлён."
    elif action == "add":
        try:
            expected_count = ChecklistAction.base_fields["expected_count"].clean(request.POST.get("expected_count"))
        except forms.ValidationError:
            return HttpResponseBadRequest()
        added = add_specimen_at_count(issue, request.user, expected_count or 0)
    else:
        return HttpResponseBadRequest()
    if fragment:
        return type_collection_fragment(request, issue, collection_notice, added)
    return redirect(reverse("coin_type", args=[issue.coin_type_id]) + f"#issue-{issue.pk}")


def type_collection_fragment(request, issue, notice="", added=None):
    updated_issue = with_specimen_controls(CoinIssue.objects.filter(pk=issue.pk), request.user).get()
    attach_type_collection([updated_issue], request.user)
    response = render(request, "coins/_type_collection_controls.html", {
        "issue": updated_issue, "collection_notice": notice, "added_specimen": added,
    })
    response.headers["X-Collection-Fragment"] = "type"
    return response


@login_required(login_url="users:login")
@require_http_methods(["GET", "POST"])
@never_cache
def issue_detail(request, pk):
    issue = get_object_or_404(
        CoinIssue.objects.select_related(ISSUE_PERIOD + "__country"),
        pk=pk, coin_type__isnull=False,
    )
    specimens = CoinSpecimen.objects.filter(issue=issue, owner=request.user, sold_on__isnull=True, exchanged_on__isnull=True, cancelled_receipt=False)
    wishes = CoinIssueWish.objects.filter(issue=issue, owner=request.user)
    form = SpecimenForm()
    if request.method == "POST":
        action = request.POST.get("action")
        if action in {"wish", "unwish"}:
            set_issue_wish(issue, request.user, wanted=action == "wish")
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


def specimen_sequence_params(request):
    if request.GET.get("sequence") != "1":
        return None
    return {
        name: request.GET[name] for name in (*ActiveInventoryFilters.base_fields, "page")
        if request.GET.get(name)
    }


def sequence_specimen_url(pk, params, anchor=""):
    path = reverse("coin_collection_specimen", args=[pk])
    query = "?" + urlencode({"sequence": "1", **params}) if params is not None else ""
    return path + query + anchor


def sequence_inventory_url(params):
    path = reverse("coin_collection_inventory")
    return f"{path}?{urlencode(params)}" if params else path


def open_next_specimen(request, pk, params, anchor=""):
    _, specimens = inventory_selection(QueryDict(urlencode(params), mutable=True), request.user)
    next_id = specimens.filter(pk__lt=pk).values_list("pk", flat=True).first()
    if next_id is not None:
        return redirect(sequence_specimen_url(next_id, params, anchor))
    messages.info(request, "Следующих экземпляров в этой выборке нет.")
    return redirect(sequence_inventory_url(params))


@login_required(login_url="users:login")
@require_http_methods(["GET", "POST"])
@never_cache
def specimen_detail(request, pk):
    specimen = get_object_or_404(
        CoinSpecimen.objects.select_related("issue__coin_type"), pk=pk, owner=request.user,
    )
    sequence = specimen_sequence_params(request)
    can_sell = can_list_specimen(request.user)
    form = SpecimenDetailForm(instance=specimen)
    sale_form = (
        SpecimenSaleForm(instance=specimen) if specimen.sold_on
        else SpecimenSaleForm(initial={"sold_on": timezone.localdate()})
    )
    sales_url = reverse("coin_collection_inventory") + "?view=sales"
    photo_errors = {}
    if request.method == "POST":
        return_url = (
            reverse("coin_collection_issue", args=[specimen.issue_id])
            if specimen.issue.coin_type_id else reverse("coin_collection_inventory")
        )
        if sequence is not None:
            return_url = sequence_inventory_url(sequence)
        action = request.POST.get("action")
        if action in {"save_next", "upload_photo_next"} and sequence is None:
            return HttpResponseBadRequest()
        if action in {"edit_sale", "restore_specimen"}:
            if not specimen.sold_on:
                messages.info(request, "Экземпляр уже в коллекции.")
                return redirect("coin_collection_specimen", pk=pk)
            if action == "edit_sale":
                sale_form = SpecimenSaleForm(request.POST)
                if not sale_form.is_valid():
                    return render_specimen_detail(request, specimen, form, sale_form, can_sell, photo_errors, status=422)
            saved = revise_specimen_sale(
                request.user, pk, request.POST.get("sale_revision"),
                sale_form.cleaned_data if action == "edit_sale" else None,
            )
            if not saved:
                messages.info(request, "Запись изменилась. Проверьте её перед повторным действием.")
                return redirect("coin_collection_specimen", pk=pk)
            if action == "restore_specimen":
                messages.success(request, "Экземпляр возвращён в коллекцию.")
                return redirect("coin_collection_specimen", pk=pk)
            messages.success(request, "Данные продажи обновлены.")
            return redirect(sales_url)
        if action == "record_sale" and specimen.sold_on:
            return redirect(sales_url)
        if specimen.sold_on or specimen.exchanged_on or specimen.cancelled_receipt:
            return HttpResponseBadRequest()
        if action == "set_intent":
            intent_form = IntentForm(request.POST)
            if "intent" not in request.POST or not intent_form.is_valid():
                return HttpResponseBadRequest()
            with transaction.atomic():
                active = get_object_or_404(
                    CoinSpecimen.objects.select_for_update(), pk=pk, owner=request.user,
                    sold_on__isnull=True, exchanged_on__isnull=True, cancelled_receipt=False,
                )
                active.intent = intent_form.cleaned_data["intent"]
                active.save(update_fields=["intent", "updated_at"])
            messages.success(request, "Отметка экземпляра сохранена.")
            return redirect(sequence_specimen_url(pk, sequence, "#specimen-intent"))
        if action == "create_listing":
            if not can_sell:
                return HttpResponseForbidden()
            created_listing, created = create_specimen_listing(request.user, pk)
            if created:
                messages.success(request, "Черновик создан. Укажите цену продажи перед публикацией.")
            return redirect("catalog:product_edit", product_id=created_listing.pk)
        if action == "remove":
            issue = specimen.issue
            with transaction.atomic():
                active = get_object_or_404(
                    CoinSpecimen.objects.select_for_update(), pk=pk, owner=request.user, sold_on__isnull=True,
                )
                if active.exchanged_on or active.cancelled_receipt or hasattr(active, "incoming_exchange"):
                    return HttpResponseBadRequest("Экземпляр связан с обменом.")
                active.delete()
            if issue.coin_type_id and request.POST.get("response") == "collection_controls":
                return type_collection_fragment(request, issue)
            return redirect(return_url)
        if action == "record_sale":
            sale_form = SpecimenSaleForm(request.POST)
            if sale_form.is_valid():
                if record_specimen_sale(request.user, pk, sale_form.cleaned_data):
                    messages.success(request, "Продажа записана.")
                else:
                    messages.info(request, "Экземпляр уже выбыл из коллекции.")
                    return redirect("coin_collection_specimen", pk=pk)
                return redirect(sales_url)
        elif action in {"save", "save_next"}:
            form = SpecimenDetailForm(request.POST, instance=specimen)
            if "storage_location" not in request.POST:
                form.fields.pop("storage_location")
            if form.is_valid():
                specimen.save(update_fields=[*form.fields, "updated_at"])
                if action == "save_next":
                    messages.success(request, "Данные экземпляра сохранены.")
                    return open_next_specimen(request, pk, sequence)
                return redirect(return_url)
        elif action in {"upload_photo", "upload_photo_next", "remove_photo"}:
            side = request.POST.get("side")
            if side not in CoinSpecimenPhoto.Side.values:
                return HttpResponseBadRequest()
            if action == "remove_photo":
                specimen.photos.filter(side=side).delete()
                return redirect(sequence_specimen_url(pk, sequence, "#photos"))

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
                if action == "upload_photo_next":
                    messages.success(request, "Фото сохранено.")
                    return open_next_specimen(request, pk, sequence, "#photos")
                return redirect(sequence_specimen_url(pk, sequence, "#photos"))
            photo_errors[side] = photo_form.errors["photo"]
        else:
            return HttpResponseBadRequest()

    return render_specimen_detail(request, specimen, form, sale_form, can_sell, photo_errors)


def render_specimen_detail(request, specimen, form, sale_form, can_sell, photo_errors, *, status=200):
    present = set(specimen.photos.values_list("side", flat=True))
    specimen.preview_side = next((side for side in CoinSpecimenPhoto.Side.values if side in present), None)
    locations = (
        storage_locations(CoinSpecimen.objects.filter(owner=request.user))
        if not (specimen.sold_on or specimen.exchanged_on or specimen.cancelled_receipt) else ()
    )
    sequence = specimen_sequence_params(request)
    return render(request, "coins/collection_specimen.html", {
        "sequence_active": sequence is not None,
        "inventory_return_url": sequence_inventory_url(sequence),
        "specimen": specimen,
        "can_sell": can_sell,
        "shop_listing": getattr(specimen, "shop_listing", None) if can_sell else None,
        "form": form,
        "storage_locations": locations,
        "sale_form": sale_form,
        "intent_form": IntentForm(initial={"intent": specimen.intent}),
        "open_record_sale": request.GET.get("record_sale") == "1",
        "exchange_received": getattr(specimen, "incoming_exchange", None),
        "edit_sale": request.GET.get("edit_sale") == "1" or (sale_form.is_bound and specimen.sold_on),
        "sale_revision": specimen.updated_at.isoformat(),
        "photo_count": len(present),
        "photo_slots": [
            {"side": side, "label": label, "present": side in present, "errors": photo_errors.get(side)}
            for side, label in CoinSpecimenPhoto.Side.choices
        ],
    }, status=status)


class ExchangeDateForm(forms.Form):
    exchanged_on = forms.DateField(
        label="Дата обмена", widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )
    def clean_exchanged_on(self):
        day = self.cleaned_data["exchanged_on"]
        if day > timezone.localdate():
            raise forms.ValidationError("Дата обмена не может быть в будущем.")
        return day


class SpecimenExchangeForm(ExchangeDateForm):
    received_issue = forms.ModelChoiceField(
        label="Полученный выпуск", queryset=CoinIssue.objects.filter(coin_type__isnull=False),
        widget=forms.HiddenInput,
    )


@transaction.atomic
def record_specimen_exchange(owner, pk, data):
    get_user_model().objects.select_for_update().get(pk=owner.pk)
    given = get_object_or_404(CoinSpecimen.objects.select_for_update(), pk=pk, owner=owner)
    if given.exchanged_on or given.sold_on or given.cancelled_receipt:
        return False
    received = CoinSpecimen.objects.create(owner=owner, issue=data["received_issue"])
    CoinSpecimenExchange.objects.create(owner=owner, given=given, received=received)
    given.exchanged_on = data["exchanged_on"]
    given.save(update_fields=["exchanged_on", "updated_at"])
    changed = Product.objects.filter(source_specimen=given, is_active=True).update(is_active=False)
    if changed:
        transaction.on_commit(CatalogCache.clear_catalog)
    return True


@login_required(login_url="users:login")
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def specimen_exchange(request, pk):
    given = get_object_or_404(CoinSpecimen.objects.select_related("issue__coin_type"), pk=pk, owner=request.user)
    if given.exchanged_on:
        return redirect("coin_collection_exchanges")
    if given.sold_on or given.cancelled_receipt:
        return HttpResponseBadRequest()
    params = request.GET.copy()
    form = SpecimenExchangeForm(initial={"exchanged_on": timezone.localdate()})
    selected = None
    if request.method == "POST":
        form = SpecimenExchangeForm(request.POST)
        if form.is_valid():
            if record_specimen_exchange(request.user, pk, form.cleaned_data):
                messages.success(request, "Обмен записан.")
            else:
                messages.info(request, "Экземпляр уже выбыл из коллекции.")
            return redirect("coin_collection_exchanges")
        if "received_issue" in form.cleaned_data:
            selected = form.cleaned_data["received_issue"]
    elif params.get("received"):
        try:
            selected = form.fields["received_issue"].clean(params["received"])
        except forms.ValidationError:
            return HttpResponseBadRequest()
        form.initial["received_issue"] = selected.pk
    issues = CoinIssue.objects.filter(coin_type__isnull=False)
    matches = search_collection_issues(issues, params, match_release_year=True) if params.get("q", "").strip() else issues.none()
    page = Paginator(matches.select_related("coin_type", ISSUE_PERIOD + "__country").order_by(
        F("year").desc(nulls_last=True), "coin_type__title", "mint", "pk",
    ), 20).get_page(params.get("page"))
    return render(request, "coins/collection_exchange.html", {
        "given": given, "exchange_form": form, "q": params.get("q", ""), "page": page, "selected": selected,
    }, status=422 if request.method == "POST" else 200)


@login_required(login_url="users:login")
@require_safe
@never_cache
def exchange_history(request):
    exchanges = owner_exchanges(request.user).order_by("-given__exchanged_on", "-pk")
    return render(request, "coins/collection_exchange_history.html", {
        "page": Paginator(exchanges, INVENTORY_PAGE_SIZE).get_page(request.GET.get("page")),
        "inventory_tab": True,
    })


def owner_exchanges(owner):
    return CoinSpecimenExchange.objects.filter(owner=owner).select_related(
        "given__issue__coin_type", "received__issue__coin_type", "received__outgoing_exchange",
    )


@transaction.atomic
def revise_exchange(owner, pk, revision, day):
    get_user_model().objects.select_for_update().get(pk=owner.pk)
    exchange = CoinSpecimenExchange.objects.select_for_update().filter(pk=pk, owner=owner).first()
    if not exchange:
        return "missing"
    specimens = CoinSpecimen.objects.select_for_update().filter(
        owner=owner, pk__in=(exchange.given_id, exchange.received_id),
    ).order_by("pk")
    entries = {entry.pk: entry for entry in specimens}
    given, received = entries[exchange.given_id], entries[exchange.received_id]
    if given.updated_at.isoformat() != revision:
        return "stale"
    if day is not None:
        given.exchanged_on = day
        given.save(update_fields=["exchanged_on", "updated_at"])
        return "edited"
    if received.sold_on or received.exchanged_on:
        return "blocked"

    exchange.delete()
    given.exchanged_on = None
    given.save(update_fields=["exchanged_on", "updated_at"])
    received.cancelled_receipt = True
    received.save(update_fields=["cancelled_receipt", "updated_at"])
    if Product.objects.filter(source_specimen=received, is_active=True).update(is_active=False):
        transaction.on_commit(CatalogCache.clear_catalog)
    return "cancelled"


@login_required(login_url="users:login")
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def exchange_detail(request, pk):
    exchange = get_object_or_404(owner_exchanges(request.user), pk=pk)
    date_form = ExchangeDateForm(initial={"exchanged_on": exchange.given.exchanged_on})
    if request.method == "POST":
        action = request.POST.get("action")
        if action not in {"edit_date", "cancel_exchange"}:
            return HttpResponseBadRequest()
        if action == "edit_date":
            date_form = ExchangeDateForm(request.POST)
        if action == "cancel_exchange" or date_form.is_valid():
            result = revise_exchange(
                request.user, pk, request.POST.get("exchange_revision"),
                date_form.cleaned_data["exchanged_on"] if action == "edit_date" else None,
            )
            if result == "edited":
                messages.success(request, "Дата обмена обновлена.")
            elif result == "cancelled":
                messages.success(request, "Обмен отменён. Отданный экземпляр возвращён в коллекцию.")
            elif result == "blocked":
                messages.info(request, "Сначала исправьте связанную сделку с полученным экземпляром.")
                return redirect("coin_collection_exchange_detail", pk=pk)
            else:
                messages.info(request, "Запись обмена изменилась. Проверьте историю обменов.")
            return redirect("coin_collection_exchanges")
    return render(request, "coins/collection_exchange_detail.html", {
        "exchange": exchange,
        "date_form": date_form,
        "exchange_revision": exchange.given.updated_at.isoformat(),
    }, status=422 if date_form.errors else 200)


class IntentForm(forms.Form):
    intent = forms.ChoiceField(label="Личная отметка", choices=CoinSpecimen.Intent.choices, required=False)


class SpecimenIntentForm(IntentForm):
    specimen_id = forms.IntegerField(min_value=1, max_value=2**63 - 1)


@login_required(login_url="users:login")
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def duplicates(request):
    active = CoinSpecimen.objects.filter(
        owner=request.user, sold_on__isnull=True, exchanged_on__isnull=True, cancelled_receipt=False,
    )
    duplicate_ids = active.order_by().values("issue_id").annotate(total=Count("pk")).filter(total__gt=1)
    location_filter = StorageLocationFilter(request.GET)
    location_filter.set_storage_locations(active.filter(issue_id__in=duplicate_ids.values("issue_id")))
    valid_location = location_filter.is_valid()
    location = location_filter.cleaned_data.get("storage_location", "")
    location_params = {"storage_location": location} if location else {}
    if request.method == "POST":
        form = SpecimenIntentForm(request.POST)
        if "intent" not in request.POST or not form.is_valid():
            return HttpResponseBadRequest()
        with transaction.atomic():
            get_user_model().objects.select_for_update().get(pk=request.user.pk)
            specimen = get_object_or_404(
                active.select_for_update(), pk=form.cleaned_data["specimen_id"],
                issue_id__in=duplicate_ids.values("issue_id"),
            )
            specimen.intent = form.cleaned_data["intent"]
            specimen.save(update_fields=["intent", "updated_at"])
        url = reverse("coin_collection_duplicates")
        page_params = location_params.copy()
        if request.GET.get("page"):
            page_params["page"] = request.GET["page"]
        page_query = "?" + urlencode(page_params) if page_params else ""
        messages.success(request, "Отметка экземпляра сохранена.")
        return redirect(f"{url}{page_query}#duplicate-{specimen.issue_id}")

    issues = CoinIssue.objects.filter(pk__in=duplicate_ids.values("issue_id")).select_related(
        "coin_type", ISSUE_PERIOD + "__country",
    ).prefetch_related(Prefetch("specimens", queryset=active.order_by("pk"), to_attr="duplicates"))
    if not valid_location:
        issues = issues.none()
    elif location:
        issues = issues.filter(Exists(active.filter(issue_id=OuterRef("pk"), storage_location=location)))
    page = Paginator(issues.order_by("coin_type__title", F("year").desc(nulls_last=True), "pk"), 15).get_page(
        request.GET.get("page"),
    )
    attach_specimen_previews([entry for issue in page for entry in issue.duplicates])
    return render(request, "coins/collection_duplicates.html", {
        "location_filter": location_filter, "location_query": urlencode(location_params),
        "page": page, "duplicates_tab": True, "intent_choices": CoinSpecimen.Intent.choices,
    })


class CollectionPresetForm(forms.Form):
    name = forms.CharField(label="Название подборки", max_length=80)
    target = forms.ChoiceField(choices=CoinCollectionPreset.Target.choices, widget=forms.HiddenInput)
    query = forms.CharField(max_length=8192, required=False, widget=forms.HiddenInput)

    def clean(self):
        data = super().clean()
        target = data.get("target")
        if not target or "query" not in data:
            return data
        try:
            requested = QueryDict(data["query"])
        except TooManyFieldsSent:
            self.add_error("query", "Слишком много параметров подборки.")
            return data
        scopes = {
            CoinCollectionPreset.Target.CHECKLIST: CollectionFilters,
            CoinCollectionPreset.Target.WISHES: CollectionScopeFilters,
            CoinCollectionPreset.Target.DUPLICATES: StorageLocationFilter,
        }
        modes = {
            "purchases": CollectionPurchaseFilters,
            "sales": CollectionInventoryFilters,
        }
        saved = {}
        if target == CoinCollectionPreset.Target.INVENTORY:
            mode = requested.get("view")
            field_class = modes.get(mode, ActiveInventoryFilters)
            if mode in modes:
                saved["view"] = mode
        else:
            field_class = scopes[target]
        saved.update({field: requested[field] for field in field_class.base_fields if requested.get(field)})
        if target == CoinCollectionPreset.Target.CHECKLIST and saved.get("status"):
            saved["keep_status"] = "1"
        data["query"] = urlencode(saved)
        return data


@login_required(login_url="users:login")
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def presets(request):
    selections = CoinCollectionPreset.objects.filter(owner=request.user)
    form = None
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "delete":
            try:
                pk = forms.IntegerField(min_value=1, max_value=2**63 - 1).clean(request.POST.get("preset_id"))
            except forms.ValidationError:
                return HttpResponseBadRequest()
            get_object_or_404(selections, pk=pk).delete()
            messages.success(request, "Подборка удалена.")
            return redirect("coin_collection_presets")
        if action != "save":
            return HttpResponseBadRequest()
        form = CollectionPresetForm(request.POST)
        if form.is_valid():
            preset, created = selections.get_or_create(
                owner=request.user, name=form.cleaned_data["name"],
                defaults={field: form.cleaned_data[field] for field in ("target", "query")},
            )
            if created:
                messages.success(request, "Подборка сохранена.")
                return redirect("coin_collection_presets")
            if preset.target == form.cleaned_data["target"] and preset.query == form.cleaned_data["query"]:
                messages.info(request, "Эта подборка уже сохранена.")
                return redirect("coin_collection_presets")
            form.add_error("name", "Подборка с таким названием уже есть.")
    return render(request, "coins/collection_presets.html", {
        "presets": selections.order_by("name", "pk"), "presets_tab": True, "preset_form": form,
    }, status=422 if form else 200)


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

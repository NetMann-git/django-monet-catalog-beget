from django.contrib import admin
from django.forms import ModelChoiceField

from .models import CoinIssue, CoinType, Continent, Country, CurrencySystem, Denomination, Period


class PeriodChoiceField(ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.country} / {obj.name}"


class CurrencySystemChoiceField(ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.period.country} / {obj.period} / {obj.name}"


@admin.register(Continent)
class ContinentAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "sort_order")


@admin.register(Country)
class CountryAdmin(admin.ModelAdmin):
    list_display = ("name", "continent", "slug")
    list_filter = ("continent",)
    list_select_related = ("continent",)
    search_fields = ("name", "slug")


@admin.register(Period)
class PeriodAdmin(admin.ModelAdmin):
    list_display = ("name", "country", "catalog_years", "slug")
    list_filter = ("country",)
    search_fields = ("name", "slug", "country__name")
    list_select_related = ("country",)
    autocomplete_fields = ("country",)


@admin.register(CurrencySystem)
class CurrencySystemAdmin(admin.ModelAdmin):
    list_display = ("name", "period", "country_name", "slug")
    list_filter = ("period__country",)
    search_fields = ("name", "slug", "period__name", "period__country__name")
    list_select_related = ("period__country",)
    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "period":
            kwargs["form_class"] = PeriodChoiceField
            kwargs["queryset"] = Period.objects.select_related("country").order_by("country__name", "name")
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    @admin.display(description="Страна или территория", ordering="period__country__name")
    def country_name(self, obj):
        return obj.period.country.name


@admin.register(Denomination)
class DenominationAdmin(admin.ModelAdmin):
    list_display = ("name", "currency_system", "period_name", "country_name", "slug")
    list_filter = ("currency_system__period__country",)
    search_fields = (
        "name", "slug", "currency_system__name", "currency_system__period__name",
        "currency_system__period__country__name",
    )
    list_select_related = ("currency_system__period__country",)
    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "currency_system":
            kwargs["form_class"] = CurrencySystemChoiceField
            kwargs["queryset"] = CurrencySystem.objects.select_related("period__country").order_by(
                "period__country__name", "period__name", "name",
            )
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    @admin.display(description="Период", ordering="currency_system__period__name")
    def period_name(self, obj):
        return obj.currency_system.period.name

    @admin.display(
        description="Страна или территория", ordering="currency_system__period__country__name",
    )
    def country_name(self, obj):
        return obj.currency_system.period.country.name


class DenominationChoiceField(ModelChoiceField):
    def label_from_instance(self, obj):
        system = obj.currency_system
        return f"{system.period.country} / {system.period} / {system} / {obj.name}"


class CoinIssueInline(admin.TabularInline):
    model = CoinIssue
    fields = ("title", "year", "mint", "variety", "mintage_unc", "mintage_bu", "mintage_proof", "mintage", "mintage_note")
    ordering = ("-year", "mint", "variety", "pk")
    extra = 0


@admin.register(CoinType)
class CoinTypeAdmin(admin.ModelAdmin):
    def get_urls(self):
        from django.urls import path
        from .quality_admin import center
        return [path('quality/', self.admin_site.admin_view(center), name='catalog_quality')] + super().get_urls()

    list_display = ("title", "denomination", "category", "metal", "catalog_number")
    list_filter = ("category",)
    list_select_related = ("denomination",)
    search_fields = ("title", "catalog_number")
    inlines = (CoinIssueInline,)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "denomination":
            kwargs["form_class"] = DenominationChoiceField
            kwargs["queryset"] = Denomination.objects.select_related(
                "currency_system__period__country"
            ).order_by("currency_system__period__country__name", "name", "pk")
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

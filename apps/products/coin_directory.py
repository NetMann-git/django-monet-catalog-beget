from django.db.models import Prefetch
from django.shortcuts import get_object_or_404, render

from .models import Continent, Country, Period


def index(request):
    countries = Country.objects.prefetch_related("periods")
    continents = Continent.objects.prefetch_related(Prefetch("countries", queryset=countries))
    return render(request, "coins/index.html", {
        "continents": continents,
        "unassigned": countries.filter(continent__isnull=True),
    })


def period_detail(request, country_slug, period_slug):
    period = get_object_or_404(
        Period.objects.select_related("country").prefetch_related("currency_systems__denominations"),
        country__slug=country_slug,
        slug=period_slug,
    )
    return render(request, "coins/period.html", {"period": period})

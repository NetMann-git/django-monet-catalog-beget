"""Keep catalogue import keys independent of public period URLs."""
from django.http import HttpResponsePermanentRedirect
from django.urls import reverse
from django.urls.converters import SlugConverter


class PeriodConverter(SlugConverter):
    def to_python(self, value):
        if value.startswith("ucoin-"):
            raise ValueError
        return "u" + value if value.startswith("coin-") else value

    def to_url(self, value):
        return str(value).removeprefix("u") if str(value).startswith("ucoin-") else str(value)


def legacy_period(request, country_slug, number):
    url = reverse("coin_period", args=[country_slug, "coin-" + number])
    query = request.META.get("QUERY_STRING")
    return HttpResponsePermanentRedirect(url + ("?" + query if query else ""))

from django.db import models


class Continent(models.Model):
    name = models.CharField("Название", max_length=100)
    slug = models.SlugField("URL", max_length=100, unique=True)
    sort_order = models.PositiveSmallIntegerField("Порядок", default=0)

    class Meta:
        verbose_name = "континент"
        verbose_name_plural = "континенты"
        ordering = ["sort_order", "name", "pk"]

    def __str__(self):
        return self.name


class Country(models.Model):
    continent = models.ForeignKey(
        Continent, on_delete=models.PROTECT, related_name="countries",
        verbose_name="Континент", null=True, blank=True,
    )
    name = models.CharField("Название", max_length=150)
    slug = models.SlugField("URL", max_length=100, unique=True)

    class Meta:
        verbose_name = "страна или территория"
        verbose_name_plural = "страны и территории"
        ordering = ["name", "pk"]

    def __str__(self):
        return self.name


class Period(models.Model):
    country = models.ForeignKey(
        Country, on_delete=models.PROTECT, related_name="periods",
        verbose_name="Страна или территория",
    )
    name = models.CharField("Название", max_length=150)
    slug = models.SlugField("URL", max_length=100)

    catalog_years = models.CharField("Годы в источнике", max_length=40, blank=True)
    source_url = models.URLField("Источник", blank=True)

    class Meta:
        verbose_name = "период"
        verbose_name_plural = "периоды"
        ordering = ["name", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["country", "slug"], name="coin_period_country_slug"),
        ]

    def __str__(self):
        return self.name


class CurrencySystem(models.Model):
    period = models.ForeignKey(
        Period, on_delete=models.PROTECT, related_name="currency_systems",
        verbose_name="Период",
    )
    name = models.CharField("Название", max_length=150)
    slug = models.SlugField("URL", max_length=100)

    class Meta:
        verbose_name = "денежная система"
        verbose_name_plural = "денежные системы"
        ordering = ["name", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["period", "slug"], name="coin_currency_period_slug"),
        ]

    def __str__(self):
        return self.name


class Denomination(models.Model):
    currency_system = models.ForeignKey(
        CurrencySystem, on_delete=models.PROTECT, related_name="denominations",
        verbose_name="Денежная система",
    )
    name = models.CharField("Номинал", max_length=100)
    slug = models.SlugField("URL", max_length=100)

    class Meta:
        verbose_name = "номинал"
        verbose_name_plural = "номиналы"
        ordering = ["name", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["currency_system", "slug"], name="coin_denomination_currency_slug",
            ),
        ]

    def __str__(self):
        return self.name

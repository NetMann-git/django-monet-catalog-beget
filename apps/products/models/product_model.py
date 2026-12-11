# apps/products/models/product_model.py
from django.core.exceptions import ValidationError
from django.db import models
from django.urls import reverse

from .badge import Badge
from .category import Category
from .brand import Brand

from apps.products.constants import (
    CURRENCY_CHOICES,
    AVAILABILITY_CHOICES,
    AVAILABILITY_IN_STOCK,
    AVAILABILITY_RESERVED,
    AVAILABILITY_SOLD,
    SHOP_CONTACT_STATUSES,
)

from easy_thumbnails.fields import ThumbnailerImageField

class Product(models.Model):
    """
    Обычная Django-модель товара (без Wagtail).
    """

    source_specimen = models.OneToOneField(
        "CoinSpecimen", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="shop_listing", editable=False,
        verbose_name="Экземпляр из коллекции",
    )

    # Основная информация
    title = models.CharField(max_length=255, verbose_name="Название")
    equipment = models.ManyToManyField(
        'EquipmentOption', blank=True, related_name='products',
        verbose_name='Комплектация',
    )

    slug = models.SlugField(unique=True, verbose_name="URL")

    image_sha256 = models.CharField(max_length=64, blank=True, default='', editable=False)

    image = ThumbnailerImageField(
        upload_to="products/",
        blank=True,
        null=True,
        verbose_name="Изображение",
    )

    badges = models.ManyToManyField(
        Badge,
        blank=True,
        related_name="products",
        verbose_name="Бейджи",
    )

    category = models.ForeignKey(
        Category,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="product_items",
        verbose_name="Категория",
    )
    
    article = models.CharField(
        max_length=100,
        blank=True,
        verbose_name="Артикул"
    )
    product_type = models.CharField(
        max_length=100,
        blank=True,
        verbose_name="Тип товара"
    )

    # Цена
    price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        verbose_name="Цена"
    )
    currency = models.CharField(
        max_length=3,
        choices=CURRENCY_CHOICES,
        default='RUB',
        verbose_name="Валюта"
    )

    # Статусы
    is_active = models.BooleanField(
        default=True,
        verbose_name="Активен"
    )
    is_featured = models.BooleanField(
        default=False,
        verbose_name="Показывать на главной"
    )

    availability_status = models.CharField(
        max_length=20,
        choices=AVAILABILITY_CHOICES,
        default=AVAILABILITY_IN_STOCK,
        verbose_name='Наличие',
    )

    shop_buyer_inquiry = models.ForeignKey(
        "appointments.CallbackRequest", on_delete=models.SET_NULL,
        null=True, blank=True, editable=False, related_name="+",
    )
    shop_reserved_from = models.CharField(max_length=20, blank=True, editable=False)

    def save(self, *args, **kwargs):
        update_fields = kwargs.get("update_fields")
        if update_fields is None or "availability_status" in update_fields:
            cleared = set()
            if self.availability_status not in (AVAILABILITY_RESERVED, AVAILABILITY_SOLD):
                self.shop_buyer_inquiry_id = None
                cleared.add("shop_buyer_inquiry")
            if self.availability_status != AVAILABILITY_RESERVED:
                self.shop_reserved_from = ""
                cleared.add("shop_reserved_from")
            if update_fields is not None:
                kwargs["update_fields"] = set(update_fields) | cleared
        return super().save(*args, **kwargs)

    short_description = models.TextField(
        blank=True,
        verbose_name="Краткое описание"
    )

    description = models.TextField(
        blank=True,
        verbose_name="Описание"
    )

    brand = models.ForeignKey(
        Brand,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="products",
        verbose_name="Бренд",
    )

    car_model = models.ForeignKey(
        'products.CarModel', on_delete=models.PROTECT,
        null=True, blank=True, related_name='products',
        verbose_name='Модель автомобиля',
    )

    def clean(self) -> None:
        """Reject a model selected from a different brand."""
        super().clean()
        if self.source_specimen_id and self.is_active and (self.price is None or self.price <= 0):
            raise ValidationError({"price": "Укажите цену продажи больше нуля перед публикацией."})
        if self.car_model_id and self.car_model.brand_id != self.brand_id:
            raise ValidationError({
                'car_model': 'Модель должна принадлежать выбранной марке.',
            })

    meta_title = models.CharField(
        max_length=255,
        blank=True,
        verbose_name="SEO Title",
        help_text="Если не заполнено, будет использоваться название товара."
    )

    meta_description = models.TextField(
        blank=True,
        verbose_name="SEO Description",
        help_text="Описание страницы для поисковых систем."
    )

    rating = models.DecimalField(
        max_digits=3,
        decimal_places=2,
        default=0,
        verbose_name="Рейтинг",
    )

    reviews_count = models.PositiveIntegerField(
        default=0,
        verbose_name="Количество отзывов",
    )

    class Meta:
        ordering = ["title"]
        verbose_name = "Товар"
        verbose_name_plural = "Товары"

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("catalog:product_detail", kwargs={"slug": self.slug})

    @property
    def accepts_shop_inquiries(self):
        return self.is_active and self.availability_status in SHOP_CONTACT_STATUSES

    @property
    def shop_status_label(self):
        if not self.is_active:
            return "Черновик"
        if self.availability_status in (AVAILABILITY_RESERVED, AVAILABILITY_SOLD):
            return self.get_availability_status_display()
        if self.accepts_shop_inquiries:
            return "В продаже"
        return self.get_availability_status_display()

    @property
    def seo_title(self):
        return self.meta_title or self.title

    @property
    def search_description(self):
        if self.meta_description:
            return self.meta_description
        if self.short_description:
            return self.short_description
        if self.description:
            return self.description[:160]
        return ""
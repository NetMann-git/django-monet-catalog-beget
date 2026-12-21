import uuid
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.urls import reverse


class CoinType(models.Model):
    class Category(models.TextChoices):
        REGULAR = "1", "Регулярный чекан"
        COMMEMORATIVE = "2", "Юбилейные монеты"
        COLLECTOR = "3", "Коллекционные монеты"
        PATTERN = "4", "Пробные монеты"

    category = models.CharField(
        "Категория чекана", max_length=1, choices=Category.choices, blank=True,
    )
    denomination = models.ForeignKey(
        "Denomination", on_delete=models.PROTECT, related_name="coin_types",
        verbose_name="Номинал",
    )
    source_url = models.URLField("Источник", blank=True)
    issue_range = models.CharField("Годы типа по источнику", max_length=50, blank=True)
    orientation = models.CharField("Соотношение сторон", max_length=100, blank=True)
    edge_inscription = models.CharField("Надпись на гурте", max_length=255, blank=True)
    obverse_description = models.TextField("Описание аверса", blank=True)
    obverse_legend = models.TextField("Надписи аверса", blank=True)
    obverse_designer = models.CharField("Автор аверса", max_length=150, blank=True)
    reverse_description = models.TextField("Описание реверса", blank=True)
    reverse_legend = models.TextField("Надписи реверса", blank=True)
    reverse_designer = models.CharField("Автор реверса", max_length=150, blank=True)
    catalog_photos = models.JSONField("Фотографии из пакета", default=dict, blank=True, editable=False)
    obverse_image = models.ImageField("Аверс", upload_to="coins/obverse/", blank=True)
    reverse_image = models.ImageField("Реверс", upload_to="coins/reverse/", blank=True)
    edge_image = models.ImageField("Гурт", upload_to="coins/edge/", blank=True)
    title = models.CharField("Название типа", max_length=255)
    description = models.TextField("Описание дизайна", blank=True)
    metal = models.CharField("Металл", max_length=100, blank=True)
    catalog_number = models.CharField("Каталожный номер", max_length=100, blank=True)
    weight_g = models.DecimalField(
        "Масса, г", max_digits=10, decimal_places=4, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0.0001"))],
    )
    diameter_mm = models.DecimalField(
        "Диаметр, мм", max_digits=8, decimal_places=3, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0.001"))],
    )
    thickness_mm = models.DecimalField(
        "Толщина, мм", max_digits=8, decimal_places=3, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0.001"))],
    )
    shape = models.CharField("Форма", max_length=100, blank=True)
    edge = models.CharField("Гурт", max_length=150, blank=True)
    composition = models.CharField("Состав сплава", max_length=150, blank=True)

    class Meta:
        verbose_name = "тип монеты"
        verbose_name_plural = "типы монет"
        ordering = ["title", "pk"]

    def __str__(self):
        return self.title


class CoinIssue(models.Model):
    coin_type = models.ForeignKey(
        CoinType, on_delete=models.PROTECT, related_name="issues",
        verbose_name="Тип монеты", null=True, blank=True,
    )
    mint = models.CharField("Монетный двор", max_length=150, blank=True)
    variety = models.CharField("Разновидность", max_length=255, blank=True)
    title = models.CharField("Название выпуска", max_length=255)
    issuer = models.CharField("Страна или эмитент", max_length=150)
    denomination = models.CharField("Номинал", max_length=100)
    year = models.IntegerField("Год выпуска", null=True, blank=True, db_index=True)
    metal = models.CharField("Металл", max_length=100, blank=True)
    catalog_number = models.CharField("Каталожный номер", max_length=100, blank=True)
    mintage = models.PositiveBigIntegerField("Тираж", null=True, blank=True)
    mintage_unc = models.PositiveBigIntegerField("Тираж UNC", null=True, blank=True)
    mintage_bu = models.PositiveBigIntegerField("Тираж BU", null=True, blank=True)
    mintage_proof = models.PositiveBigIntegerField("Тираж Proof", null=True, blank=True)
    mintage_unc_unknown = models.BooleanField("Количество UNC неизвестно", default=False)
    mintage_bu_unknown = models.BooleanField("Количество BU неизвестно", default=False)
    mintage_proof_unknown = models.BooleanField("Количество Proof неизвестно", default=False)
    mintage_note = models.CharField("Примечание к тиражу", max_length=255, blank=True)
    weight_g = models.DecimalField(
        "Масса, г", max_digits=10, decimal_places=4, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0.0001"))],
    )
    diameter_mm = models.DecimalField(
        "Диаметр, мм", max_digits=8, decimal_places=3, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0.001"))],
    )
    thickness_mm = models.DecimalField(
        "Толщина, мм", max_digits=8, decimal_places=3, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0.001"))],
    )
    shape = models.CharField("Форма", max_length=100, blank=True)
    edge = models.CharField("Гурт", max_length=150, blank=True)
    composition = models.CharField("Состав сплава", max_length=150, blank=True)

    class Meta:
        verbose_name = "выпуск монеты"
        verbose_name_plural = "выпуски монет"
        ordering = ["title", "pk"]

    def __str__(self):
        return self.title


class CoinSpecimen(models.Model):
    class Condition(models.TextChoices):
        UNC = "UNC", "UNC"
        AU = "AU", "AU"
        XF = "XF", "XF"
        VF = "VF", "VF"
        F = "F", "F"
        VG = "VG", "VG"
        G = "G", "G"
        PR = "PR", "PR"

    class Finish(models.TextChoices):
        UNC = "UNC", "UNC"
        BU = "BU", "BU"
        PROOF = "PROOF", "Proof"

    class Intent(models.TextChoices):
        NONE = "", "Без отметки"
        EXCHANGE = "exchange", "На обмен"
        SALE = "sale", "На продажу"

    intent = models.CharField("Личная отметка", max_length=8, choices=Intent.choices, blank=True, default=Intent.NONE)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="coin_specimens",
        verbose_name="Владелец", null=True, blank=True,
    )
    finish = models.CharField("Качество чеканки", max_length=5, choices=Finish.choices, blank=True)
    issue = models.ForeignKey(
        CoinIssue, on_delete=models.PROTECT, related_name="specimens",
        verbose_name="Выпуск",
    )
    condition = models.CharField("Состояние", max_length=3, choices=Condition.choices, blank=True)
    sync_uuid = models.UUIDField(default=uuid.uuid4, null=True, unique=True, editable=False)
    purchase_request_id = models.UUIDField(null=True, unique=True, editable=False)
    purchase_date = models.DateField("Дата покупки", null=True, blank=True)
    purchase_price = models.DecimalField(
        "Цена покупки", max_digits=14, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0"))],
    )
    purchase_currency = models.CharField(
        "Валюта покупки", max_length=3, blank=True,
        validators=[RegexValidator(r"\A[A-Z]{3}\Z", "Укажите трёхбуквенный код валюты, например RUB или EUR.")],
    )
    cancelled_receipt = models.BooleanField("Получение по отменённому обмену", default=False)
    exchanged_on = models.DateField("Дата обмена", null=True, blank=True)
    sold_on = models.DateField("Дата продажи", null=True, blank=True)
    sale_price = models.DecimalField(
        "Цена продажи", max_digits=14, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    sale_currency = models.CharField(
        "Валюта продажи", max_length=3, blank=True,
        validators=[RegexValidator(r"\A[A-Z]{3}\Z", "Укажите трёхбуквенный код валюты, например RUB или EUR.")],
    )
    estimated_value = models.DecimalField(
        "Оценочная стоимость", max_digits=14, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0"))],
    )
    source = models.CharField("Источник покупки", max_length=255, blank=True)
    storage_location = models.CharField("Место хранения", max_length=160, blank=True)
    notes = models.TextField("Личные заметки", blank=True)
    created_at = models.DateTimeField("Добавлен", auto_now_add=True)
    updated_at = models.DateTimeField("Обновлён", auto_now=True)

    def save(self, *args, **kwargs):
        # A form opened before assignment must not write an old NULL back.
        if not self._state.adding and self.pk is not None:
            if "sync_uuid" in (kwargs.get("update_fields") or ()):
                raise ValueError("UUID назначается только при создании или проверенной сверке.")
            if kwargs.get("update_fields") is None and not args:
                kwargs["update_fields"] = [
                    f.attname for f in self._meta.concrete_fields
                    if not f.primary_key and f.name != "sync_uuid" and f.attname in self.__dict__
                ]
        super().save(*args, **kwargs)

    class Meta:
        verbose_name = "экземпляр монеты"
        verbose_name_plural = "экземпляры монет"
        ordering = ["-pk"]

    def __str__(self):
        return f"{self.issue} · №{self.pk}" if self.pk else str(self.issue)


class CoinCollectionPreset(models.Model):
    class Target(models.TextChoices):
        CHECKLIST = "coin_collection", "Погодовка"
        INVENTORY = "coin_collection_inventory", "Мои экземпляры"
        WISHES = "coin_collection_wishes", "Хочу купить"
        DUPLICATES = "coin_collection_duplicates", "Дубли"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    name = models.CharField("Название подборки", max_length=80)
    target = models.CharField(max_length=32, choices=Target.choices)
    query = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "name"], name="coin_preset_unique_owner_name"),
        ]

    def get_absolute_url(self):
        path = reverse(self.Target(self.target))
        return f"{path}?{self.query}" if self.query else path


class CoinSpecimenExchange(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    given = models.OneToOneField(CoinSpecimen, on_delete=models.RESTRICT, related_name="outgoing_exchange")
    received = models.OneToOneField(CoinSpecimen, on_delete=models.RESTRICT, related_name="incoming_exchange")

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(given=models.F("received")), name="coin_exchange_distinct_specimens",
            ),
        ]


class CoinIssueWish(models.Model):
    class Priority(models.IntegerChoices):
        HIGH = 3, "Очень хочу"
        MEDIUM = 2, "Желательно найти"
        LOW = 1, "Если попадётся"
        NONE = 0, "Без приоритета"

    priority = models.PositiveSmallIntegerField(choices=Priority.choices, default=Priority.NONE)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    issue = models.ForeignKey(CoinIssue, on_delete=models.CASCADE, related_name="collection_wishes")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "issue"], name="coin_issue_wish_owner_issue"),
        ]


class CoinSpecimenPhoto(models.Model):
    class Side(models.TextChoices):
        OBVERSE = "obverse", "Аверс"
        REVERSE = "reverse", "Реверс"
        EDGE = "edge", "Гурт"

    specimen = models.ForeignKey(CoinSpecimen, on_delete=models.CASCADE, related_name="photos")
    side = models.CharField(max_length=7, choices=Side.choices)
    content_type = models.CharField(max_length=16)
    image = models.BinaryField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["specimen", "side"], name="coin_specimen_photo_unique_side"),
        ]


class CoinImportReceipt(models.Model):
    """Keep initial merge retries idempotent even after a specimen is removed."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    operation = models.CharField(max_length=64, unique=True)
    checksum = models.CharField(max_length=64)
    added = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

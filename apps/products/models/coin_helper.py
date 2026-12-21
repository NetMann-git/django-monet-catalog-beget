import uuid

from django.conf import settings
from django.db import models


class CoinHelper(models.Model):
    class Role(models.TextChoices):
        OBSERVER = "observer", "Наблюдатель"
        HELPER = "helper", "Помощник"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    public_id = models.UUIDField(unique=True, default=uuid.uuid4, editable=False)
    name = models.CharField("Имя или псевдоним", max_length=80)
    role = models.CharField("Роль", choices=Role.choices, max_length=8, default=Role.OBSERVER)
    denominations = models.ManyToManyField("Denomination", related_name="+")
    reserved = models.ManyToManyField("CoinIssue", through="HelperHold", related_name="+", blank=True)
    invite_hash = models.CharField(max_length=64, blank=True, editable=False)
    device_hash = models.CharField(max_length=64, blank=True, editable=False)
    expires = models.DateTimeField(null=True, editable=False)
    regular = models.BooleanField("Регулярный чекан", default=True)
    commemorative = models.BooleanField("Юбилейные монеты", default=True)

    class Meta:
        ordering = ["name", "pk"]


class HelperHold(models.Model):
    trip = models.PositiveIntegerField(default=0)
    packed = models.BooleanField(default=False)
    quantity = models.PositiveIntegerField(default=1)
    helper = models.ForeignKey(CoinHelper, on_delete=models.CASCADE, db_column="coinhelper_id")
    issue = models.ForeignKey("CoinIssue", on_delete=models.CASCADE, db_column="coinissue_id")

    class Meta:
        db_table = "products_coinhelper_reserved"
        unique_together = [("helper", "issue")]


class HelperGoal(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    issue = models.ForeignKey("CoinIssue", on_delete=models.CASCADE)
    quantity = models.PositiveIntegerField(default=1)  # zero means unlimited

    class Meta:
        unique_together = [("owner", "issue")]


class HelperReceipt(models.Model):
    """Keep the request ID even when a hold is exhausted or recreated."""
    token = models.UUIDField(primary_key=True, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)
    quantity = models.PositiveIntegerField()


class CoinPhotoGuide(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    coin_type = models.ForeignKey("CoinType", on_delete=models.CASCADE)
    points = models.JSONField(default=dict)

    class Meta:
        unique_together = [("owner", "coin_type")]


class CoinQuestion(models.Model):
    class Status(models.TextChoices):
        NEW = "new", "Ожидает ответа"
        KEEP = "keep", "Отложите монету"
        PASS = "pass", "Не нужна"
        DETAIL = "detail", "Нужно другое фото"
        ANSWER = "answer", "Есть ответ"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    helper = models.ForeignKey(CoinHelper, null=True, on_delete=models.SET_NULL)
    sender = models.CharField(max_length=80)
    created = models.DateTimeField(auto_now_add=True)
    note = models.CharField(max_length=500, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.NEW)
    reply = models.CharField(max_length=1000, blank=True)
    answered = models.DateTimeField(null=True)
    obverse = models.BinaryField(null=True)
    reverse = models.BinaryField(null=True)
    edge = models.BinaryField(null=True)
    sides = models.CharField(max_length=32)

    class Meta:
        ordering = ["-created", "id"]

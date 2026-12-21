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
    reserved = models.ManyToManyField("CoinIssue", related_name="+", blank=True)
    invite_hash = models.CharField(max_length=64, blank=True, editable=False)
    device_hash = models.CharField(max_length=64, blank=True, editable=False)
    expires = models.DateTimeField(null=True, editable=False)

    class Meta:
        ordering = ["name", "pk"]

from django.db import models


class EuroTrainingPhoto(models.Model):
    coin = models.ForeignKey("CoinType", verbose_name="Тип монеты", on_delete=models.CASCADE)
    jpeg = models.BinaryField()
    fingerprint = models.CharField(max_length=64, unique=True, editable=False)
    consent = models.CharField("Версия согласия", max_length=32, editable=False)
    received = models.DateTimeField("Получено", auto_now_add=True)
    approved = models.BooleanField("Проверено и одобрено", default=False, db_index=True)

    class Meta:
        verbose_name = "фото евро для обучения"
        verbose_name_plural = "Фото евро для обучения"
        ordering = ["approved", "-received"]

    def __str__(self):
        return f"Фото №{self.pk} · {self.coin.title}"

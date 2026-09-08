from django.db import models


class Currency(models.TextChoices):
    EUR = "EUR", "Euro"

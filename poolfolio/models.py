from django.core.exceptions import ValidationError
from django.db import models


class ImmutableQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Finalized accounting records cannot be updated")

    def delete(self):
        raise ValidationError("Finalized accounting records cannot be deleted")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValidationError("Finalized accounting records cannot be updated")


class ImmutableModel(models.Model):
    objects = ImmutableQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Finalized accounting records cannot be updated")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Finalized accounting records cannot be deleted")

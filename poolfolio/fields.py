from decimal import Decimal

from django.db import models


class ExactDecimalField(models.DecimalField):
    """A DecimalField that avoids SQLite's 15-significant-digit float conversion."""

    def get_internal_type(self) -> str:
        return "ExactDecimalField"

    def db_type(self, connection) -> str:
        if connection.vendor == "sqlite":
            return "text"
        return f"numeric({self.max_digits}, {self.decimal_places})"

    def get_db_prep_value(self, value, connection, prepared=False):
        if value is None:
            return None
        decimal = self.to_python(value)
        if connection.vendor == "sqlite":
            return format(decimal, f".{self.decimal_places}f")
        return decimal

    def from_db_value(self, value, expression, connection):
        if value is None or isinstance(value, Decimal):
            return value
        return Decimal(str(value))

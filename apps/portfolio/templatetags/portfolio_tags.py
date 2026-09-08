from decimal import Decimal, InvalidOperation

from django import template

from poolfolio.decimal_utils import display_detail, display_money

register = template.Library()


def _decimal(value) -> Decimal:
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0")


@register.filter
def eur(value) -> str:
    return f"€{display_money(_decimal(value)):,.2f}"


@register.filter
def precise_money(value) -> str:
    return f"€{_decimal(value):,.8f}"


@register.filter
def units(value) -> str:
    return f"{display_detail(_decimal(value)):,.12f}"


@register.filter
def percentage(value) -> str:
    return f"{_decimal(value).quantize(Decimal('0.01')):,.2f}%"


@register.filter
def signed_class(value) -> str:
    decimal = _decimal(value)
    if decimal > 0:
        return "value-positive"
    if decimal < 0:
        return "value-negative"
    return "text-body-secondary"

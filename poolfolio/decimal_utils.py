from collections.abc import Iterator
from contextlib import contextmanager
from decimal import ROUND_HALF_EVEN, Context, Decimal, localcontext

MONEY_MAX_DIGITS = 28
MONEY_DECIMAL_PLACES = 8
QUANTITY_MAX_DIGITS = 48
QUANTITY_DECIMAL_PLACES = 24
UNIT_NAV_MAX_DIGITS = 48
UNIT_NAV_DECIMAL_PLACES = 24
ACCOUNTING_PRECISION = 50

ZERO = Decimal("0")
ONE = Decimal("1")
MONEY_DISPLAY_QUANTUM = Decimal("0.01")
DETAIL_DISPLAY_QUANTUM = Decimal("0.000000000001")
MONEY_STORAGE_QUANTUM = Decimal("0.00000001")
CASH_SETTLEMENT_QUANTUM = Decimal("0.01")
QUANTITY_STORAGE_QUANTUM = Decimal("0.000000000000000000000001")
UNIT_NAV_STORAGE_QUANTUM = Decimal("0.000000000000000000000001")


def decimal_value(value: Decimal | int | str, *, field_name: str = "value") -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"{field_name} must be a Decimal, integer, or decimal string, not float")
    try:
        return value if isinstance(value, Decimal) else Decimal(value)
    except (TypeError, ValueError) as exc:
        raise TypeError(f"{field_name} must be a valid decimal value") from exc


@contextmanager
def accounting_context() -> Iterator[Context]:
    with localcontext(Context(prec=ACCOUNTING_PRECISION, rounding=ROUND_HALF_EVEN)) as context:
        yield context


def display_money(value: Decimal) -> Decimal:
    return value.quantize(MONEY_DISPLAY_QUANTUM, rounding=ROUND_HALF_EVEN)


def display_detail(value: Decimal) -> Decimal:
    return value.quantize(DETAIL_DISPLAY_QUANTUM, rounding=ROUND_HALF_EVEN)


def money_value(value: Decimal | int | str, *, field_name: str = "amount") -> Decimal:
    return decimal_value(value, field_name=field_name).quantize(
        MONEY_STORAGE_QUANTUM, rounding=ROUND_HALF_EVEN
    )


def settlement_money_value(
    value: Decimal | int | str, *, field_name: str = "amount"
) -> Decimal:
    return decimal_value(value, field_name=field_name).quantize(
        CASH_SETTLEMENT_QUANTUM, rounding=ROUND_HALF_EVEN
    )


def quantity_value(value: Decimal | int | str, *, field_name: str = "quantity") -> Decimal:
    return decimal_value(value, field_name=field_name).quantize(
        QUANTITY_STORAGE_QUANTUM, rounding=ROUND_HALF_EVEN
    )


def unit_nav_value(value: Decimal | int | str, *, field_name: str = "unit NAV") -> Decimal:
    return decimal_value(value, field_name=field_name).quantize(
        UNIT_NAV_STORAGE_QUANTUM, rounding=ROUND_HALF_EVEN
    )

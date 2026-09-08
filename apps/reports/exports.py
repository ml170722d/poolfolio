import csv

from django.http import HttpResponse

from apps.ledger.models import LedgerEvent
from apps.members.models import Member
from apps.portfolio.engine import value_portfolio
from apps.securities.models import PriceSnapshot


def _csv_response(filename: str, headers: tuple[str, ...], rows) -> HttpResponse:
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    writer = csv.writer(response)
    writer.writerow(headers)
    writer.writerows(rows)
    return response


def export_members() -> HttpResponse:
    return _csv_response(
        "members.csv",
        ("id", "name", "email", "active", "created_at"),
        (
            (member.pk, member.name, member.email, member.active, member.created_at.isoformat())
            for member in Member.objects.all()
        ),
    )


def export_transactions() -> HttpResponse:
    events = LedgerEvent.objects.select_related("member", "fund", "security", "created_by")
    return _csv_response(
        "transaction-ledger.csv",
        (
            "id",
            "group_id",
            "sequence",
            "timestamp",
            "event_type",
            "member",
            "fund",
            "security",
            "cash_amount",
            "share_quantity",
            "security_price",
            "internal_unit_quantity",
            "internal_unit_nav",
            "fee",
            "currency",
            "external_reference",
            "reversal_of",
            "created_by",
            "created_at",
            "notes",
        ),
        (
            (
                event.pk,
                event.group_id,
                event.sequence,
                event.timestamp.isoformat(),
                event.event_type,
                event.member.name if event.member else "",
                event.fund.name if event.fund else "",
                event.security.ticker if event.security else "",
                event.cash_amount if event.cash_amount is not None else "",
                event.share_quantity if event.share_quantity is not None else "",
                event.security_price if event.security_price is not None else "",
                event.internal_unit_quantity if event.internal_unit_quantity is not None else "",
                event.internal_unit_nav if event.internal_unit_nav is not None else "",
                event.fee,
                event.currency,
                event.external_reference or "",
                event.reversal_of_id or "",
                event.created_by.get_username() if event.created_by else "",
                event.created_at.isoformat(),
                event.notes,
            )
            for event in events
        ),
    )


def export_fund_ownership() -> HttpResponse:
    portfolio = value_portfolio()
    rows = (
        (
            fund_value.fund.pk,
            fund_value.fund.name,
            fund_value.fund.security.ticker,
            portfolio.members[member_id].member.name,
            units,
            units / fund_value.total_units * 100,
            fund_value.member_values[member_id],
            fund_value.unit_nav,
        )
        for fund_value in portfolio.funds.values()
        for member_id, units in fund_value.member_units.items()
    )
    return _csv_response(
        "fund-ownership.csv",
        (
            "fund_id",
            "fund",
            "ticker",
            "member",
            "internal_units",
            "fund_ownership_percentage",
            "current_value",
            "internal_unit_nav",
        ),
        rows,
    )


def export_current_portfolio() -> HttpResponse:
    portfolio = value_portfolio()
    member_rows = [
        (
            "MEMBER",
            member.member.name,
            "",
            member.cash,
            member.investment_value,
            member.total_value,
            member.ownership_percentage,
            "",
            "",
        )
        for member in portfolio.members.values()
    ]
    fund_rows = [
        (
            "FUND",
            fund.fund.name,
            fund.fund.security.ticker,
            fund.fund_cash,
            fund.market_value,
            fund.nav,
            "",
            fund.security_quantity,
            fund.total_units,
        )
        for fund in portfolio.funds.values()
    ]
    return _csv_response(
        "current-portfolio.csv",
        (
            "record_type",
            "name",
            "ticker",
            "cash",
            "investment_market_value",
            "total_value",
            "portfolio_ownership_percentage",
            "security_shares",
            "internal_units",
        ),
        member_rows + fund_rows,
    )


def export_price_history() -> HttpResponse:
    prices = PriceSnapshot.objects.select_related("security", "created_by")
    return _csv_response(
        "price-history.csv",
        ("security", "timestamp", "price", "currency", "source", "created_by", "created_at"),
        (
            (
                price.security.ticker,
                price.timestamp.isoformat(),
                price.price,
                price.currency,
                price.source,
                price.created_by.get_username() if price.created_by else "",
                price.created_at.isoformat(),
            )
            for price in prices
        ),
    )

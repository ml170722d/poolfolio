import csv
from abc import ABC, abstractmethod
from dataclasses import dataclass
from io import StringIO

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.funds.models import Fund, FundStatus
from apps.ledger.exceptions import AccountingError
from apps.ledger.models import EventType
from apps.ledger.services import (
    FundingAllocation,
    buy_investment,
    record_dividend,
    record_external_deposit,
    record_external_withdrawal,
    record_fee,
    record_stock_split,
    record_tax,
    redeem_from_fund,
    sell_security,
    subscribe_many,
    transfer_member_cash,
)
from apps.members.models import Member
from apps.securities.models import PriceSource, Security
from apps.securities.services import record_price


@dataclass(frozen=True)
class ImportResult:
    imported_rows: int


class BrokerImporter(ABC):
    @abstractmethod
    def import_text(self, text: str, *, created_by) -> ImportResult:
        raise NotImplementedError


class ManualCSVImporter(BrokerImporter):
    required_columns = {"event_type", "timestamp", "external_reference"}

    def _member(self, value: str) -> Member:
        if not value:
            raise AccountingError("A member name or id is required")
        if value.isdigit():
            return Member.objects.get(pk=int(value))
        return Member.objects.get(name=value)

    def _security(self, ticker: str) -> Security:
        if not ticker:
            raise AccountingError("A security ticker is required")
        return Security.objects.get(ticker=ticker.upper())

    def _fund(self, ticker: str) -> Fund:
        return Fund.objects.get(
            security__ticker=ticker.upper(),
            status=FundStatus.ACTIVE,
        )

    def _timestamp(self, value: str):
        timestamp = parse_datetime(value)
        if timestamp is None or timezone.is_naive(timestamp):
            raise AccountingError("Timestamp must be an ISO 8601 value with a timezone")
        return timestamp

    @transaction.atomic
    def import_text(self, text: str, *, created_by=None) -> ImportResult:
        reader = csv.DictReader(StringIO(text))
        if reader.fieldnames is None or not self.required_columns.issubset(reader.fieldnames):
            missing = sorted(self.required_columns - set(reader.fieldnames or []))
            raise AccountingError(f"CSV is missing required columns: {', '.join(missing)}")

        imported = 0
        for row_number, row in enumerate(reader, start=2):
            try:
                self._import_row(row, created_by=created_by)
            except (
                AccountingError,
                Member.DoesNotExist,
                Security.DoesNotExist,
                Fund.DoesNotExist,
                TypeError,
                ValueError,
            ) as exc:
                message = "; ".join(exc.messages) if isinstance(exc, AccountingError) else str(exc)
                raise AccountingError(f"CSV row {row_number}: {message}") from exc
            imported += 1
        return ImportResult(imported_rows=imported)

    def _import_row(self, row: dict[str, str], *, created_by) -> None:
        event_type = (row.get("event_type") or "").strip().upper()
        timestamp = self._timestamp(row.get("timestamp") or "")
        reference = (row.get("external_reference") or "").strip()
        if not reference:
            raise AccountingError("Every imported row requires an external_reference")
        common = {
            "timestamp": timestamp,
            "external_reference": reference,
            "notes": row.get("notes") or "",
            "created_by": created_by,
        }

        if event_type == EventType.EXTERNAL_DEPOSIT:
            record_external_deposit(
                member=self._member(row.get("member") or ""),
                amount=row.get("amount") or "",
                **common,
            )
        elif event_type == EventType.EXTERNAL_WITHDRAWAL:
            record_external_withdrawal(
                member=self._member(row.get("member") or ""),
                amount=row.get("amount") or "",
                **common,
            )
        elif event_type == EventType.FUND_SUBSCRIPTION:
            subscribe_many(
                fund=self._fund(row.get("ticker") or ""),
                allocations=[
                    FundingAllocation(
                        self._member(row.get("member") or ""), row.get("amount") or ""
                    )
                ],
                valuation_price=row.get("valuation_price") or None,
                **common,
            )
        elif event_type == EventType.FUND_REDEMPTION:
            redeem_from_fund(
                member=self._member(row.get("member") or ""),
                fund=self._fund(row.get("ticker") or ""),
                amount=row.get("amount") or "",
                valuation_price=row.get("valuation_price") or None,
                **common,
            )
        elif event_type == EventType.SECURITY_BUY:
            member = self._member(row.get("member") or "")
            buy_investment(
                security=self._security(row.get("ticker") or ""),
                share_quantity=row.get("shares") or "",
                security_price=row.get("price") or "",
                fee=row.get("fee") or "0",
                allocations=[FundingAllocation(member, row.get("amount") or "")],
                valuation_price=row.get("valuation_price") or None,
                **common,
            )
        elif event_type == EventType.SECURITY_SELL:
            sell_security(
                fund=self._fund(row.get("ticker") or ""),
                share_quantity=row.get("shares") or "",
                security_price=row.get("price") or "",
                fee=row.get("fee") or "0",
                **common,
            )
        elif event_type == EventType.DIVIDEND:
            record_dividend(
                fund=self._fund(row.get("ticker") or ""),
                amount=row.get("amount") or "",
                withholding_tax=row.get("withholding_tax") or "0",
                **common,
            )
        elif event_type in {EventType.FEE, EventType.TAX}:
            target = (
                {"member": self._member(row["member"])}
                if row.get("member")
                else {"fund": self._fund(row.get("ticker") or "")}
            )
            service = record_fee if event_type == EventType.FEE else record_tax
            service(amount=row.get("amount") or "", **target, **common)
        elif event_type == EventType.TRANSFER:
            transfer_member_cash(
                source=self._member(row.get("member") or ""),
                destination=self._member(row.get("destination_member") or ""),
                amount=row.get("amount") or "",
                **common,
            )
        elif event_type == EventType.STOCK_SPLIT:
            record_stock_split(
                fund=self._fund(row.get("ticker") or ""),
                ratio=row.get("ratio") or "",
                post_split_price=row.get("price") or None,
                **common,
            )
        elif event_type == "PRICE":
            record_price(
                security=self._security(row.get("ticker") or ""),
                price=row.get("price") or "",
                timestamp=timestamp,
                source=PriceSource.CSV,
                created_by=created_by,
            )
        else:
            raise AccountingError(f"Unsupported CSV event_type: {event_type}")


class InteractiveBrokersFlexImporter(BrokerImporter):
    def import_text(self, text: str, *, created_by) -> ImportResult:
        raise NotImplementedError("Interactive Brokers Flex import is not implemented in version 1")

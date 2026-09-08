# Manual CSV import

CSV imports run as one database transaction. If any row fails, no rows from that file remain. Every
imported transaction row requires a unique `external_reference` so the same broker activity cannot
be posted twice.

Required columns:

```csv
event_type,timestamp,external_reference
```

Useful superset header:

```csv
event_type,timestamp,external_reference,member,destination_member,ticker,amount,shares,price,valuation_price,fee,withholding_tax,ratio,notes
```

Timestamps must be ISO 8601 values with a timezone, for example `2026-09-08T14:30:00+02:00`.
Members may be identified by exact name or numeric id. Securities are identified by ticker.

## Supported rows

| `event_type` | Required data |
| --- | --- |
| `EXTERNAL_DEPOSIT` | `member`, `amount` |
| `EXTERNAL_WITHDRAWAL` | `member`, `amount` |
| `FUND_SUBSCRIPTION` | `member`, `ticker`, `amount`; `valuation_price` when history lacks a price |
| `FUND_REDEMPTION` | `member`, `ticker`, `amount`; enough Fund cash must already exist |
| `SECURITY_BUY` | `member`, `ticker`, `amount`, `shares`, `price`; optional `fee` |
| `SECURITY_SELL` | `ticker`, `shares`, `price`; optional `fee` |
| `DIVIDEND` | `ticker`, `amount`; optional `withholding_tax` |
| `FEE` / `TAX` | `amount` and either `member` or `ticker` |
| `TRANSFER` | `member` (source), `destination_member`, `amount` |
| `STOCK_SPLIT` | `ticker`, `ratio`; optional post-split `price` |
| `PRICE` | `ticker`, `price` |

A CSV purchase supports one funding member per row. Use the web purchase form for a simultaneous
multi-member allocation because it guarantees one shared pre-transaction unit NAV across all rows.
The version 1 importer intentionally does not infer owners or transform broker trades into ambiguous
beneficial allocations.

Example:

```csv
event_type,timestamp,external_reference,member,ticker,amount,shares,price,fee,notes
EXTERNAL_DEPOSIT,2026-01-02T09:00:00+01:00,BANK-2026-001,Father,,13700,,,,Initial deposit
SECURITY_BUY,2026-01-02T10:00:00+01:00,IBKR-TRADE-001,Father,VWRL,13700,100,137,0,First purchase
```

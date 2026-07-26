"""Load the seeded return records and aggregate them per SKU.

Root cause is a pattern across many returns of the same SKU, so we aggregate
each SKU's returns (rate vs. store average, reason mix, timing, carrier/route
concentration, representative comments) and hand that to the analyzer.
"""
from __future__ import annotations

import csv
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from app.config import get_settings

settings = get_settings()


@dataclass
class Return:
    id: int
    sku: str
    product_name: str
    reason: str
    carrier: str
    route: str
    days_after_delivery: int
    return_date: str  # ISO date the return was initiated (YYYY-MM-DD)
    comment: str
    disposition: str


@dataclass
class SkuAggregate:
    sku: str
    product_name: str
    units_sold: int
    return_count: int
    return_rate: float                      # 0..1
    reasons: dict                           # reason -> count
    top_carrier_route: tuple                # (carrier, route, share 0..1)
    days_min: int
    days_max: int
    days_avg: float
    dispositions: dict                      # disposition -> count
    comments: list = field(default_factory=list)


def load() -> tuple[list[Return], dict, float]:
    """Return (all records, {sku: SkuAggregate}, store-wide return rate)."""
    catalog = _load_catalog()
    returns = _load_returns(catalog)
    aggregates = _aggregate(returns, catalog)

    total_units = sum(c["units_sold"] for c in catalog.values()) or 1
    store_rate = len(returns) / total_units
    return returns, aggregates, store_rate


def _load_catalog() -> dict:
    catalog: dict = {}
    with open(Path(settings.skus_csv), newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            catalog[row["sku"]] = {
                "product_name": row["product_name"],
                "units_sold": int(row["units_sold"]),
            }
    return catalog


def _load_returns(catalog: dict) -> list[Return]:
    returns: list[Return] = []
    with open(Path(settings.returns_csv), newline="", encoding="utf-8") as f:
        for i, row in enumerate(csv.DictReader(f)):
            name = catalog.get(row["sku"], {}).get("product_name", row["sku"])
            returns.append(
                Return(
                    id=i,
                    sku=row["sku"],
                    product_name=name,
                    reason=row["reason"],
                    carrier=row["carrier"],
                    route=row["route"],
                    days_after_delivery=int(row["days_after_delivery"]),
                    return_date=row["return_date"],
                    comment=row["comment"],
                    disposition=row["disposition"],
                )
            )
    return returns


def _aggregate(returns: list[Return], catalog: dict) -> dict:
    by_sku: dict[str, list[Return]] = defaultdict(list)
    for r in returns:
        by_sku[r.sku].append(r)

    aggregates: dict[str, SkuAggregate] = {}
    for sku, items in by_sku.items():
        info = catalog.get(sku, {"product_name": sku, "units_sold": len(items)})
        units = info["units_sold"] or len(items)
        days = [r.days_after_delivery for r in items]
        route_counts = Counter((r.carrier, r.route) for r in items)
        (carrier, route), n = route_counts.most_common(1)[0]

        aggregates[sku] = SkuAggregate(
            sku=sku,
            product_name=info["product_name"],
            units_sold=units,
            return_count=len(items),
            return_rate=len(items) / units,
            reasons=dict(Counter(r.reason for r in items)),
            top_carrier_route=(carrier, route, round(n / len(items), 2)),
            days_min=min(days),
            days_max=max(days),
            days_avg=round(sum(days) / len(days), 1),
            dispositions=dict(Counter(r.disposition for r in items)),
            comments=[r.comment for r in items],
        )
    return aggregates

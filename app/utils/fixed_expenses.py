"""An expense concept may carry a price that does not change.

The extra is JSON: {"amount": 25, "currency": "USD"}. A plain note, such as the
navaid warning, is not a price. A concept without that price stays a manual upload.
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

from app.utils.money import to_decimal

CURRENCIES = frozenset({"USD", "VES", "EUR"})

# Planning marks that can become an expense. Liters only count when a number was written.
MARKS: tuple[tuple[str, str, bool], ...] = (
    ("dosa_noted", "dosa", False),
    ("departure_fee_noted", "departure_tax", False),
    ("planned_fuel", "fuel", True),
    ("international_expenses", "international", False),
)


def fixed_price(extra: str | None) -> tuple[Decimal, str] | None:
    text = (extra or "").strip()
    if not text.startswith("{"):
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    amount = to_decimal(data.get("amount"))
    currency = str(data.get("currency") or "").strip().upper()
    if amount is None or amount <= 0 or currency not in CURRENCIES:
        return None
    return amount, currency


def marked(value: Any, liters: bool) -> bool:
    if liters:
        amount = value if isinstance(value, (int, float, Decimal)) else to_decimal(value)
        return amount is not None and Decimal(str(amount)) > 0
    return value is True or value in ("true", 1, "1")


def concepts_to_register(payload: dict[str, Any], priced: set[str]) -> list[str]:
    """Concept codes that this operation marked and that have a fixed price."""
    return [
        concept
        for flag, concept, liters in MARKS
        if concept in priced and marked(payload.get(flag), liters)
    ]

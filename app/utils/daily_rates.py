"""One BCV quote per calendar day: bolivars per dollar and bolivars per euro.

The super admin writes the pair. An expense of that day freezes it. Bolivars
need no quote. A missing or inactive day falls back to the live official read.
"""

from __future__ import annotations

import json
import math
from datetime import date
from typing import Any

from app.exceptions.admin import AdminError
from app.integrations.exchange_rate.client import MAX_RATE, MIN_RATE

DAILY_RATES_CATALOG = "daily_rates"


def quotes_from_extra(extra: str | None) -> tuple[float, float] | None:
    """Bolivars per USD and per EUR, or None when the stored text is not a quote."""
    if not extra or not str(extra).lstrip().startswith("{"):
        return None
    try:
        data = json.loads(extra)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    usd = _number(data.get("usd"))
    eur = _number(data.get("eur"))
    if usd is None or eur is None:
        return None
    if not MIN_RATE <= usd <= MAX_RATE or not MIN_RATE <= eur <= MAX_RATE:
        return None
    return round(usd, 4), round(eur, 4)


def normalize_daily_rate(code: str | None, extra: str | None) -> tuple[str, str, str, int]:
    """Date code, display name, stored JSON and a sort key that puts newer days first."""
    raw = (code or "").strip()
    try:
        day = date.fromisoformat(raw)
    except ValueError:
        raise AdminError(
            "validation", "La fecha de la tasa debe ser AAAA-MM-DD.", field="code"
        ) from None
    if day.isoformat() != raw:
        raise AdminError("validation", "La fecha de la tasa debe ser AAAA-MM-DD.", field="code")
    found = quotes_from_extra(extra if _looks_like_quote(extra) else _pack_loose(extra))
    if found is None:
        raise AdminError(
            "validation",
            "Indica la tasa en bolívares del dólar y del euro.",
            field="extra",
        )
    usd, eur = found
    stored = json.dumps({"usd": usd, "eur": eur}, separators=(",", ":"))
    name = day.strftime("%d/%m/%Y")
    order = 99_999_999 - int(day.strftime("%Y%m%d"))
    return day.isoformat(), name, stored, order


def _looks_like_quote(extra: str | None) -> bool:
    return bool(extra) and str(extra).lstrip().startswith("{")


def _pack_loose(extra: str | None) -> str | None:
    """Accept `36.5,40.2` from a spreadsheet import. Anything else stays unchanged."""
    if not extra or "," not in extra or extra.lstrip().startswith("{"):
        return extra
    left, _, right = extra.partition(",")
    usd = _number(left)
    eur = _number(right)
    if usd is None or eur is None:
        return extra
    return json.dumps({"usd": usd, "eur": eur})


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        text = value.strip().replace(",", ".")
        if text == "":
            return None
        try:
            number = float(text)
        except ValueError:
            return None
    else:
        return None
    if not math.isfinite(number):
        return None
    return number

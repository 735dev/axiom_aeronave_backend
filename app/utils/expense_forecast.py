"""What an operation is expected to cost before it is paid.

Administration needs it one or two days ahead to hand over the money. Nothing is invented:
a line without a price says so and stays out of the total.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from typing import Any

from app.utils.money import to_decimal
from app.utils.route_order import parse_stops

_CENT = Decimal("0.01")
LEG_SEPARATOR = "-"


@dataclass(frozen=True)
class PriceReference:
    """The last price paid for the same thing. It guides; it never enters the total."""

    amount_base: Decimal
    day: date | None = None


@dataclass(frozen=True)
class Registered:
    """Expenses this flight already has for a concept. Without an amount, the reader may
    know that it was recorded but not how much it was."""

    count: int
    amount_base: Decimal | None = None


@dataclass(frozen=True)
class ForecastLine:
    concept: str
    quantity: Decimal | None = None
    unit: str | None = None
    unit_price: Decimal | None = None
    amount_base: Decimal | None = None
    #: known | missing_price | prepaid | by_invoice | registered
    state: str = "missing_price"
    reference: PriceReference | None = None
    registered: int = 0


@dataclass(frozen=True)
class ExpenseForecast:
    lines: list[ForecastLine] = field(default_factory=list)
    legs: list[str] = field(default_factory=list)
    #: The last tow price, known before anybody writes how many tows this flight needs.
    tow_reference: PriceReference | None = None

    @property
    def total_base(self) -> Decimal:
        return sum((line.amount_base or Decimal(0) for line in self.lines), Decimal(0))

    @property
    def missing(self) -> list[str]:
        return [line.concept for line in self.lines if line.state == "missing_price"]


def _code(value: object) -> str:
    return value.strip().upper() if isinstance(value, str) else ""


def _on(value: object) -> bool:
    return value is True or value in ("true", "1", 1)


def _positive(value: object) -> Decimal | None:
    number = to_decimal(value)
    return number if number is not None and number > 0 else None


def route_legs(payload: dict[str, Any]) -> list[str]:
    """Each takeoff and landing as `ORIGIN-DESTINATION`, in the order they are flown."""
    stops = parse_stops(payload.get("stops"))

    def group(position: str) -> list[str]:
        return [_code(s["airport"]) for s in stops if s["position"] == position and s["airport"]]

    out = [_code(payload.get("origin")), *group("outbound"), _code(payload.get("destination"))]
    onward = group("after_destination")
    back_to = _code(payload.get("return_destination")) or _code(payload.get("return_airport"))
    if payload.get("regime") == "rav_91":
        back_to = _code(payload.get("return_airport")) or back_to
    segments = [[*out, *onward]]
    if back_to:
        departs = _code(payload.get("return_origin")) or (onward[-1] if onward else out[-1])
        segments.append([departs, *group("return"), back_to, *group("after_return")])
    return [
        f"{start}{LEG_SEPARATOR}{end}"
        for points in segments
        for start, end in zip(points, points[1:])
        if start and end and start != end
    ]


def _with_registered(line: ForecastLine, done: Registered | None) -> ForecastLine:
    """What was really spent replaces the estimate. A DOSA per leg closes with the last leg."""
    if done is None or line.state in ("prepaid", "by_invoice"):
        return line
    complete = line.concept != "dosa" or done.count >= (line.quantity or 0)
    return replace(
        line,
        amount_base=done.amount_base,
        state="registered" if complete else "missing_price",
        registered=done.count,
    )


def build_forecast(
    payload: dict[str, Any],
    references: dict[str, PriceReference] | None = None,
    registered: dict[str, Registered] | None = None,
) -> ExpenseForecast:
    known = references or {}
    legs = route_legs(payload)
    lines: list[ForecastLine] = []

    tows = _positive(payload.get("tow_count"))
    if tows is not None:
        price = _positive(payload.get("tow_unit_price"))
        lines.append(
            ForecastLine(
                "towing",
                quantity=tows,
                unit_price=price,
                amount_base=(tows * price).quantize(_CENT) if price is not None else None,
                state="known" if price is not None else "missing_price",
                reference=known.get("towing"),
            )
        )
    if _on(payload.get("catering")):
        # The FBO bills its services once a month: that catering is not paid with this flight.
        by_fbo = _on(payload.get("fbo_processed"))
        amount = None if by_fbo else _positive(payload.get("catering_amount"))
        state = "by_invoice" if by_fbo else "known" if amount is not None else "missing_price"
        lines.append(
            ForecastLine(
                "catering",
                amount_base=amount.quantize(_CENT) if amount is not None else None,
                state=state,
                reference=None if by_fbo else known.get("catering"),
            )
        )
    if legs:
        # One DOSA per leg: every stop pays, even one made only to refuel.
        lines.append(
            ForecastLine(
                "dosa", quantity=Decimal(len(legs)), unit="legs", reference=known.get("dosa")
            )
        )
    liters = _positive(payload.get("fuel_quantity")) or _positive(payload.get("planned_fuel"))
    if liters is not None:
        # Prepaid to the supplier: administration needs the liters, not cash for the flight.
        lines.append(ForecastLine("fuel", quantity=liters, unit="liters", state="prepaid"))
    done = registered or {}
    return ExpenseForecast(
        lines=[_with_registered(line, done.get(line.concept)) for line in lines],
        legs=legs,
        tow_reference=known.get("towing"),
    )


def _number(value: Decimal) -> str:
    text = f"{value:,.2f}".replace(",", " ").replace(".", ",").replace(" ", ".")
    return text.removesuffix(",00")


def forecast_summary(code: str, forecast: ExpenseForecast) -> str:
    """One line for the notice administration receives."""
    names = {"towing": "remolques", "catering": "catering", "dosa": "DOSA", "fuel": "combustible"}
    parts = [code]
    if forecast.total_base > 0:
        parts.append(f"Previsto: {_number(forecast.total_base)} USD")
    for line in forecast.lines:
        name = names[line.concept]
        if line.concept == "towing" and line.unit_price is not None:
            parts.append(
                f"{_number(line.quantity or Decimal(0))} {name} × {_number(line.unit_price)} USD"
            )
        elif line.concept == "fuel":
            parts.append(f"{_number(line.quantity or Decimal(0))} L de {name} prepagado")
        elif line.state == "by_invoice":
            parts.append(f"{name} por factura del FBO")
        elif line.amount_base is not None:
            parts.append(f"{name} {_number(line.amount_base)} USD")
        elif line.quantity is not None:
            parts.append(f"{_number(line.quantity)} {name} sin monto")
        else:
            parts.append(f"{name} sin monto")
    return " · ".join(parts)

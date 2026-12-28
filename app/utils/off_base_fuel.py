"""Fuel quantities are associated with the actual receipts in the operation."""

import json
from decimal import Decimal
from typing import Any, Iterable

from app.config.tickets import AMOUNT_MAX
from app.exceptions.tickets import TicketError
from app.utils.money import to_decimal

FIELD = "off_base_fuel_entries"
RECEIPT_FIELD = "off_base_fuel_file"


def fuel_receipt_total(payload: dict[str, Any], attachments: Iterable[Any]) -> Decimal:
    receipt_ids = {str(file.id) for file in attachments if file.field_key == RECEIPT_FIELD}
    if not receipt_ids:
        raise TicketError(
            "validation",
            "Adjunta un comprobante por cada abastecimiento fuera de base.",
            RECEIPT_FIELD,
        )
    raw = payload.get(FIELD)
    if not raw:
        # A previous version stored the quantity once, with a single receipt.
        legacy = to_decimal(payload.get("off_base_fuel_liters"))
        if len(receipt_ids) == 1 and legacy is not None and 0 < legacy <= AMOUNT_MAX:
            return legacy
    else:
        try:
            entries = json.loads(raw)
        except (TypeError, ValueError):
            entries = None
        if isinstance(entries, list):
            seen = set()
            total = Decimal(0)
            for entry in entries:
                if not isinstance(entry, dict):
                    break
                file_id = entry.get("file_id")
                liters = to_decimal(entry.get("liters"))
                if (
                    not isinstance(file_id, str)
                    or file_id not in receipt_ids
                    or file_id in seen
                    or liters is None
                    or not 0 < liters <= AMOUNT_MAX
                ):
                    break
                seen.add(file_id)
                total += liters
            else:
                if seen == receipt_ids and total <= AMOUNT_MAX:
                    return total
    raise TicketError(
        "validation", "Registra los litros de cada comprobante de combustible fuera de base.", FIELD
    )

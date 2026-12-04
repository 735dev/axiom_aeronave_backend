"""Rules for putting several operation tickets on one invoice."""

from __future__ import annotations

from uuid import UUID


def grouping_error(tickets: list[tuple[bool, UUID | None]]) -> str | None:
    """Each item is (is_root, client_id). None when the set can share one invoice."""
    if not tickets:
        return "La factura necesita al menos una operación."
    if any(not is_root for is_root, _client in tickets):
        return "Solo una operación entra en la factura. El gasto sigue en su ticket."
    clients = {client for _root, client in tickets}
    if None in clients or len(clients) != 1:
        return "Todas las operaciones de la factura tienen que ser del mismo cliente."
    return None

"""The maintenance approval is for the exact findings that the crew recorded."""

from __future__ import annotations

from typing import Any

from app.config.tickets import DecisionValue


def findings_summary(payload: dict[str, Any]) -> str:
    findings = payload.get("preflight_findings") or []
    return (
        "Novedades de prevuelo: "
        + ", ".join(findings)
        + " · "
        + str(payload.get("preflight_detail") or "")
        + " · ATA "
        + str(payload.get("preflight_ata_chapter") or "")
    )


def clearance_granted(payload: dict[str, Any], decisions: list[Any]) -> bool:
    report = next((item for item in decisions if item.step_code == "preflight"), None)
    approval = next((item for item in decisions if item.step_code == "preflight_clearance"), None)
    return bool(
        report
        and report.decision == DecisionValue.DONE.value
        and approval
        and approval.decision == DecisionValue.DONE.value
        and approval.decided_at >= report.decided_at
        and report.observation == findings_summary(payload)
        and approval.observation == report.observation
        and payload.get("preflight_airworthy") is True
    )


def base_fuel_pending(payload: dict[str, Any], decisions: list[Any]) -> bool:
    planned = payload.get("planned_fuel") or 0
    needs_base = payload.get("fuel_requested") is True or (
        payload.get("off_base") is not True and isinstance(planned, (int, float)) and planned > 0
    )
    return needs_base and not any(
        item.step_code == "ground" and item.decision == DecisionValue.DONE.value
        for item in decisions
    )


def preflight_required(
    payload: dict[str, Any], decisions: list[Any], *, linked_arrival: bool = False
) -> bool:
    """Keep the recorded history of flights that predate the prevuelo workflow."""
    if isinstance(payload.get("preflight_findings"), list) or any(
        item.step_code == "preflight" for item in decisions
    ):
        return True
    return not (
        payload.get("actual_departure")
        or payload.get("actual_arrival")
        or linked_arrival
        or any(
            item.step_code == "requirements" and item.decision == DecisionValue.DONE.value
            for item in decisions
        )
    )


def preflight_problem(payload: dict[str, Any], decisions: list[Any]) -> str | None:
    if base_fuel_pending(payload, decisions):
        return "Registra primero el abastecimiento de combustible de apoyo en tierra."
    report = next((item for item in decisions if item.step_code == "preflight"), None)
    if (
        payload.get("crew_inspection") is not True
        or report is None
        or report.decision != DecisionValue.DONE.value
        or report.observation != findings_summary(payload)
    ):
        return "Registra la verificación de prevuelo de la tripulación antes de confirmar el vuelo."
    if payload.get("preflight_findings") and not clearance_granted(payload, decisions):
        return (
            "Vuelo bloqueado: falta el visto bueno de mantenimiento para las novedades de prevuelo."
        )
    return None

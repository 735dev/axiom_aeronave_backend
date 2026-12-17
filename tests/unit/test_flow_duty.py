from app.utils.flow_duty import (
    FlowDecision,
    FlowField,
    FlowStep,
    FlowUser,
    flow_duties,
)

PILOT = FlowUser("p1", "Cap. Rodríguez")
OTHER = FlowUser("p2", "Cap. Alonso")
GROUND = FlowUser("g1", "Apoyo en Tierra")
EXECUTIVE = FlowUser("e1", "Gerencia")

STEPS = [
    FlowStep("planning", "Planificación", "pilot", "Piloto", False),
    FlowStep("requirements", "Requerimientos del piloto", "pilot", "Piloto", False),
    FlowStep("ground", "Apoyo en tierra", "ground", "Tierra", False),
    FlowStep("sign_captain", "Firma del capitán", "pilot", "Piloto", True),
    FlowStep("sign_general", "Firma de la gerencia", "executive", "Gerencia", True),
]

USERS = {
    "pilot": [OTHER, PILOT],
    "ground": [GROUND],
    "executive": [EXECUTIVE],
}

SLIP = FlowField("fuel_slip_file", "ground", "Vale de combustible", "file", "when:fuel_requested")


def duties(**extra):
    base = dict(
        steps=STEPS,
        decisions=[],
        users_by_role=USERS,
        fields=[SLIP],
        payload={},
        captain="Cap. Rodríguez",
        copilot=None,
    )
    base.update(extra)
    return flow_duties(**base)


def test_the_named_captain_owns_the_pilot_steps():
    rows, gaps = duties()
    by_step = {row.step_code: row for row in rows}
    assert by_step["planning"].full_name == "Cap. Rodríguez"
    assert by_step["requirements"].full_name == "Cap. Rodríguez"
    assert by_step["sign_captain"].user_id == "p1"
    assert by_step["ground"].full_name == "Apoyo en Tierra"
    assert by_step["sign_general"].full_name == "Gerencia"
    assert gaps == []


def test_a_captain_who_is_not_a_user_falls_back_to_the_area():
    rows, _gaps = duties(captain="Alguien que no existe")
    pilot = next(row for row in rows if row.step_code == "requirements")
    assert pilot.full_name == "Cap. Alonso"


def test_a_closed_step_drops_out_and_a_rejected_one_stays():
    rows, _gaps = duties(
        decisions=[
            FlowDecision("planning", "not_applicable", False),
            FlowDecision("requirements", "done", False),
            FlowDecision("ground", "rejected", False),
            FlowDecision("sign_captain", "done", False),
            FlowDecision("sign_general", "done", True),
        ]
    )
    assert [row.step_code for row in rows] == ["ground", "sign_captain"]


def test_a_fuel_slip_is_pending_only_while_fuel_was_requested_and_the_file_is_empty():
    closed, _gaps = duties(payload={})
    ground = next(row for row in closed if row.step_code == "ground")
    assert ground.pending == ("Apoyo en tierra",)

    asked, _gaps = duties(payload={"fuel_requested": True})
    ground = next(row for row in asked if row.step_code == "ground")
    assert ground.pending == ("Vale de combustible",)

    filed, _gaps = duties(payload={"fuel_requested": True, "fuel_slip_file": "doc-1"})
    ground = next(row for row in filed if row.step_code == "ground")
    assert ground.pending == ("Apoyo en tierra",)


def test_an_area_with_a_user_is_not_a_gap():
    dispatch = FlowStep("dispatch", "Despacho", "dispatch", "Despacho", False)
    _rows, empty = duties(steps=[*STEPS, dispatch])
    assert [gap.role_code for gap in empty] == ["dispatch"]
    _rows, filled = duties(
        steps=[*STEPS, dispatch],
        users_by_role={**USERS, "dispatch": [FlowUser("d1", "Despacho")]},
    )
    assert filled == []

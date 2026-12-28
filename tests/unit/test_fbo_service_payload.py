"""Servicios del FBO: las opciones del formulario y las de la ficha."""

from types import SimpleNamespace

from app.utils.ticket_payload import catalogs_needed, validate_payload


def field(**kw):
    base = dict(
        key="fbo_services",
        type="checkbox_group",
        catalog=None,
        options=[{"value": "flight_plan", "label": "Plan de vuelo"}],
        required=False,
        read_only=False,
        edit_permission=None,
        label="Servicios",
        depends_on="when:fbo_name",
    )
    return SimpleNamespace(**{**base, **kw})


def name_field():
    return SimpleNamespace(
        key="fbo_name",
        type="select",
        catalog="fbos",
        options=None,
        required=False,
        read_only=False,
        edit_permission=None,
        label="FBO",
        depends_on=None,
    )


def run(incoming, *, catalogs=None, owners=None, existing=None):
    return validate_payload(
        [field(), name_field()],
        incoming,
        existing=existing,
        creating=False,
        held=frozenset(),
        catalogs=catalogs
        or {"fbos": {"caracas_flight_service"}, "fbo_services": {"cfs__handling"}},
        service_owners=owners,
    )


def test_the_service_catalog_is_loaded_with_the_field():
    assert catalogs_needed([field(), name_field()], ["fbo_services"]) == {"fbo_services"}


def test_a_service_of_the_chosen_fbo_is_stored():
    result = run(
        {"fbo_name": "caracas_flight_service", "fbo_services": ["cfs__handling"]},
        owners={"cfs__handling": "caracas_flight_service"},
    )
    assert not result.errors
    assert result.payload["fbo_services"] == ["cfs__handling"]


def test_a_service_of_another_fbo_is_rejected():
    result = run(
        {"fbo_name": "caracas_flight_service", "fbo_services": ["otro__hielo"]},
        catalogs={"fbos": {"caracas_flight_service"}, "fbo_services": {"otro__hielo"}},
        owners={"otro__hielo": "otro"},
    )
    assert result.errors["fbo_services"] == "Ese servicio no es de este FBO"


def test_the_form_option_stays_valid_without_a_catalog_row():
    result = run(
        {"fbo_name": "caracas_flight_service", "fbo_services": ["flight_plan"]},
        owners={},
    )
    assert not result.errors
    assert result.payload["fbo_services"] == ["flight_plan"]

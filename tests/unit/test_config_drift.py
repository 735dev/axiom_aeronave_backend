from app.scripts.apply_ticket_status import beyond_seed
from app.utils.config_drift import TypeState, config_drift
from app.utils.seed_loader import SeedData, load_seeds


def current_state(seeds: SeedData):
    types = {
        spec["code"]: TypeState(
            fields={f["key"]: {o["value"] for o in f.get("options") or []} for f in spec["fields"]},
            steps={step["code"] for step in spec.get("steps") or []},
            statuses={status["code"] for status in spec["statuses"]},
        )
        for spec in seeds.ticket_types
    }
    roles = {
        role["code"]: {*role["permissions"], *seeds.role_type_grants.get(role["code"], [])}
        for role in seeds.roles
    }
    return types, roles


def test_a_database_equal_to_the_seed_has_no_drift():
    seeds = load_seeds()
    drift = config_drift(seeds, *current_state(seeds))
    assert drift.missing == [] and drift.grants == []


def test_a_missing_field_option_and_step_are_named():
    seeds = load_seeds()
    types, roles = current_state(seeds)
    types["expense"].fields["payment_method"].discard("card")
    del types["expense"].fields["payment_proof"]
    types["operation"].steps.discard("preflight")
    del types["inac_permit"]
    assert set(config_drift(seeds, types, roles).missing) == {
        "opción expense.payment_method=card",
        "campo expense.payment_proof",
        "paso operation.preflight",
        "tipo inac_permit",
    }


def test_different_permissions_are_listed_apart():
    seeds = load_seeds()
    types, roles = current_state(seeds)
    roles["pilot"].add("invoices.view")
    roles["admin"].discard("invoices.view")
    drift = config_drift(seeds, types, roles)
    assert drift.missing == []
    assert drift.grants == ["pilot tiene de más invoices.view", "admin no tiene invoices.view"]


def test_the_status_upgrade_stops_at_what_the_seed_gives():
    seeds = load_seeds()
    wanted = {"tickets.status.operation", "tickets.status.expense"}
    assert beyond_seed("admin", wanted, seeds) == {"tickets.status.operation"}
    assert beyond_seed("a_role_of_the_client", wanted, seeds) == set()
    assert beyond_seed("superuser", wanted, seeds) == set()

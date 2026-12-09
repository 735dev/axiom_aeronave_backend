from app.utils.fixed_expenses import concepts_to_register, fixed_price


def test_a_note_is_not_a_price():
    assert fixed_price("Bloquea el despacho") is None
    assert fixed_price("") is None


def test_a_fixed_price_needs_amount_and_currency():
    amount, currency = fixed_price('{"amount": 25, "currency": "usd"}')
    assert amount == 25
    assert currency == "USD"
    assert fixed_price('{"amount": 0, "currency": "USD"}') is None


def test_only_a_marked_priced_concept_is_registered():
    payload = {"dosa_noted": True, "planned_fuel": 400, "departure_fee_noted": False}
    assert concepts_to_register(payload, {"dosa", "fuel"}) == ["dosa", "fuel"]
    assert concepts_to_register(payload, set()) == []

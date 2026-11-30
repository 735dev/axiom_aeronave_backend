"""Daily BCV quotes: one date, bolivars per dollar and per euro."""

import pytest

from app.exceptions.admin import AdminError
from app.utils.daily_rates import normalize_daily_rate, quotes_from_extra


def test_a_pair_of_quotes_is_stored_with_the_date_as_code():
    code, name, extra, order = normalize_daily_rate("2026-11-30", '{"usd": 36.5, "eur": 40}')
    assert code == "2026-11-30"
    assert name == "30/11/2026"
    assert quotes_from_extra(extra) == (36.5, 40.0)
    assert order == 99_999_999 - 20261130


def test_a_spreadsheet_pair_is_accepted():
    _code, _name, extra, _order = normalize_daily_rate("2026-01-02", "100, 110")
    assert quotes_from_extra(extra) == (100.0, 110.0)


def test_a_date_that_is_not_a_day_is_refused():
    with pytest.raises(AdminError):
        normalize_daily_rate("30/11/2026", '{"usd": 1, "eur": 1}')


def test_a_missing_euro_is_refused():
    with pytest.raises(AdminError):
        normalize_daily_rate("2026-11-30", '{"usd": 36.5}')


def test_garbage_is_not_a_quote():
    assert quotes_from_extra("domestic") is None
    assert quotes_from_extra(None) is None

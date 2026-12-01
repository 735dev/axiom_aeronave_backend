"""The passenger total follows the three age groups and stays put when they are empty."""

from types import SimpleNamespace

from app.utils.headcount import stamp_headcount


def fields(*keys: str) -> list[SimpleNamespace]:
    return [SimpleNamespace(key=key) for key in keys]


def test_a_filled_group_replaces_the_total():
    payload = {"passengers": 9, "passengers_adults": 2, "passengers_minors": "1", "passengers_seniors": 0}
    stamp_headcount(fields("passengers", "passengers_adults", "passengers_minors", "passengers_seniors"), payload)
    assert payload["passengers"] == 3


def test_an_old_total_stays_when_the_groups_are_blank():
    payload = {"passengers": 4, "passengers_adults": "", "passengers_minors": None}
    stamp_headcount(fields("passengers", "passengers_adults", "passengers_minors", "passengers_seniors"), payload)
    assert payload["passengers"] == 4

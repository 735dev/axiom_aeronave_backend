"""The passenger total follows the three age groups and stays put when they are empty."""

from types import SimpleNamespace

from app.utils.headcount import stamp_headcount


def fields(*keys: str) -> list[SimpleNamespace]:
    return [SimpleNamespace(key=key) for key in keys]


def test_a_filled_group_replaces_the_total():
    payload = {
        "passengers": 9,
        "passengers_adults": 2,
        "passengers_minors": "1",
        "passengers_seniors": 0,
    }
    stamp_headcount(
        fields("passengers", "passengers_adults", "passengers_minors", "passengers_seniors"),
        payload,
    )
    assert payload["passengers"] == 3


def test_the_manifest_must_name_every_selected_person():
    from app.utils.headcount import manifest_size_issue

    assert manifest_size_issue({"passengers": 3}, 3) is None
    assert manifest_size_issue({}, 2) is None
    short = manifest_size_issue({"passengers": 3}, 1)
    assert short is not None and "3" in short and "1" in short
    one = manifest_size_issue({"passengers": 1}, 0)
    assert one is not None and "1 persona" in one


def test_an_old_total_stays_when_the_groups_are_blank():
    payload = {"passengers": 4, "passengers_adults": "", "passengers_minors": None}
    stamp_headcount(
        fields("passengers", "passengers_adults", "passengers_minors", "passengers_seniors"),
        payload,
    )
    assert payload["passengers"] == 4

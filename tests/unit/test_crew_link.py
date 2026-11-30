"""Fixed crew follows the aircraft, and only when the person is a real user."""

from app.utils.crew_link import desired_aircraft, fill_sheet_people, sheet_people

TAIL = "YV2822"


def test_sheet_people_reads_captain_and_copilot():
    assert sheet_people('{"captain":" Ana ","copilot":"Luis"}') == ("Ana", "Luis")
    assert sheet_people("") == ("", "")
    assert sheet_people("no-json") == ("", "")


def test_a_named_pilot_takes_the_tail_and_the_previous_one_leaves():
    assert (
        desired_aircraft(
            "pilot",
            "Ana",
            "YV3143",
            tail=TAIL,
            captain="Ana",
            copilot="",
            captain_found=True,
            copilot_found=False,
        )
        == TAIL
    )
    assert (
        desired_aircraft(
            "pilot",
            "Luis",
            TAIL,
            tail=TAIL,
            captain="Ana",
            copilot="",
            captain_found=True,
            copilot_found=False,
        )
        is None
    )


def test_a_name_that_is_not_a_user_does_not_move_the_current_pilot():
    kept = desired_aircraft(
        "pilot",
        "Luis",
        TAIL,
        tail=TAIL,
        captain="Richard Ollarves",
        copilot="",
        captain_found=False,
        copilot_found=False,
    )
    assert kept is not None
    assert not isinstance(kept, str)


def test_clearing_the_captain_releases_the_pilot_on_that_tail():
    assert (
        desired_aircraft(
            "pilot",
            "Luis",
            TAIL,
            tail=TAIL,
            captain="",
            copilot="",
            captain_found=False,
            copilot_found=False,
        )
        is None
    )


def test_operation_fills_only_an_empty_field_with_a_known_person():
    payload = {"aircraft": TAIL, "captain": "", "copilot": "Ya escrito"}
    fill_sheet_people(
        payload,
        aircraft_key="aircraft",
        captain_key="captain",
        copilot_key="copilot",
        sheets={TAIL: '{"captain":"Ana","copilot":"Ya escrito"}'},
        captains={"Ana"},
        copilots=set(),
    )
    assert payload["captain"] == "Ana"
    assert payload["copilot"] == "Ya escrito"

    unknown = {"aircraft": TAIL}
    fill_sheet_people(
        unknown,
        aircraft_key="aircraft",
        captain_key="captain",
        copilot_key="copilot",
        sheets={TAIL: '{"captain":"Richard Ollarves"}'},
        captains=set(),
        copilots=set(),
    )
    assert "captain" not in unknown

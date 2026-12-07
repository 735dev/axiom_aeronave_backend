"""Runway limits for the Transvalor fleet.

The 30 Nov 2026 room named two airports the King (YV2822) cannot use: Paramillo
(SVPM) and Anaco (SVAN). Vivian did not send the rest of the list. The lengths
below are the longest open runway in OurAirports (runways.csv, read 4 Dec 2026).
Elevations are from OurAirports airports.csv the same day.

Performance, published, not measured here:

* King Air 300 (BE-300, the YV2822 sheet, ramp 14,100 lb): takeoff field length
  2,208 ft at sea level ISA and 3,700 ft at 5,000 ft / 25 °C (JetAV BE-300
  table). Landing 2,480 ft (King Air 300 brochure, Sprinkle).
* Cheyenne II (PA-31T, the YV3143 sheet, 9,000 lb): 1,980 ft over a 50 ft
  obstacle at sea level and 2,650 ft at 5,000 ft / 25 °C (JetAV / Rising Up).
  Landing 2,480 ft over 50 ft (Rising Up).

A field at or above 3,000 ft uses the hot/high takeoff figure. A lower field
uses the longer of the sea-level takeoff and the sea-level landing. Anaco is
long enough on those figures (1,260 m at 721 ft) and stays blocked because the
room said so. Los Roques (SVRS, 840 m at 17 ft) is the shortest runway on the
17 Nov list and still clears the sea-level figure, so it is not blocked.
PZO is the same runway as SVPR. An airport that is not in this table is not
blocked by length.
"""

from __future__ import annotations

# Company blocks. Length is not the reason for Anaco.
RUNWAY_BLOCKS: dict[str, frozenset[str]] = {
    "YV2822": frozenset({"SVPM", "SVAN"}),
}

RUNWAY_NAMES = {
    "SVPM": "Paramillo",
    "SVAN": "Anaco",
    "SVRS": "Los Roques",
}

# model code on the aircraft row -> which published card applies
_KIND = {
    "king_air_300": "king_air_300",
    "pa_31t": "pa_31t",
    "cheyenne": "pa_31t",
}

# tail -> card, when the operation has no model yet
_TAIL_KIND = {
    "YV2822": "king_air_300",
    "YV3143": "pa_31t",
}

# metres required: (sea level, hot/high). Sea level is max(takeoff, landing).
_NEED_M = {
    "king_air_300": (756, 1128),
    "pa_31t": (756, 808),
}

# longest open runway in metres, elevation in feet
RUNWAYS: dict[str, tuple[int, int]] = {
    "KFXE": (1829, 13),
    "MDPC": (3100, 47),
    "MPTO": (3050, 135),
    "MROC": (3012, 3021),
    "PZO": (2050, 472),
    "SBBV": (2700, 276),
    "SBEG": (2700, 264),
    "SEQM": (4098, 7841),
    "SKBO": (3800, 8361),
    "SKCG": (2600, 4),
    "SPZO": (3397, 10860),
    "SVAC": (1826, 640),
    "SVAN": (1260, 721),
    "SVBC": (3000, 30),
    "SVBM": (2850, 2042),
    "SVBS": (2087, 1338),
    "SVCB": (1685, 197),
    "SVCP": (2015, 33),
    "SVCS": (2000, 2145),
    "SVCU": (3100, 14),
    "SVGI": (2007, 42),
    "SVJC": (2800, 75),
    "SVLF": (2025, 305),
    "SVMC": (3000, 239),
    "SVMD": (1630, 5007),
    "SVMG": (3180, 74),
    "SVMI": (3500, 234),
    "SVMT": (2100, 224),
    "SVPA": (2521, 245),
    "SVPC": (2124, 32),
    "SVPM": (1090, 3313),
    "SVPR": (2050, 472),
    "SVRS": (840, 17),
    "SVSA": (1870, 1312),
    "SVSO": (3045, 1083),
    "SVSR": (1957, 154),
    "SVST": (1920, 861),
    "SVSZ": (2693, 32),
    "SVTC": (1680, 16),
    "SVVA": (3000, 1411),
    "SVVG": (3245, 250),
    "SVVL": (2070, 2060),
    "TNCA": (2743, 60),
    "TNCB": (2880, 20),
    "TNCC": (3410, 29),
}

_HIGH_FT = 3000


def performance_kind(aircraft: str | None, model: str | None) -> str | None:
    """Which published card applies, from the model code or, failing that, the tail."""
    chosen = _KIND.get((model or "").strip().lower())
    if chosen:
        return chosen
    tail = (aircraft or "").strip().upper()
    return _TAIL_KIND.get(tail)


def required_runway_m(kind: str, elevation_ft: int) -> int:
    low, high = _NEED_M[kind]
    return high if elevation_ft >= _HIGH_FT else low


def blocked_airport(
    aircraft: str | None,
    points: list[str],
    model: str | None = None,
) -> str | None:
    """First route point this tail cannot use, or none."""
    if not aircraft:
        return None
    tail = aircraft.strip().upper()
    banned = RUNWAY_BLOCKS.get(tail, frozenset())
    kind = performance_kind(tail, model)
    for point in points:
        code = point.strip().upper()
        if code in banned:
            return code
        if kind is None:
            continue
        measured = RUNWAYS.get(code)
        if measured is None:
            continue
        length_m, elevation_ft = measured
        if length_m < required_runway_m(kind, elevation_ft):
            return code
    return None


def runway_message(aircraft: str, airport: str, model: str | None = None) -> str:
    place = RUNWAY_NAMES.get(airport, airport)
    tail = aircraft.strip().upper()
    named = airport in RUNWAY_BLOCKS.get(tail, frozenset())
    measured = RUNWAYS.get(airport)
    kind = performance_kind(tail, model)
    if named or measured is None or kind is None:
        return f"{aircraft} no opera en {place} ({airport}): la pista no da para esa aeronave."
    length_m, elevation_ft = measured
    need = required_runway_m(kind, elevation_ft)
    return (
        f"{aircraft} no opera en {place} ({airport}): "
        f"la pista mide {length_m} m y esta aeronave necesita {need} m."
    )

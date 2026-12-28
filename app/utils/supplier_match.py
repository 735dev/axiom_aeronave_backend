"""Match the supplier printed on a receipt with the names the company keeps in its catalog.

Only the same name counts: case, accents, punctuation and the legal suffix do not. Anything
looser would file an expense under somebody else.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from app.utils.slug import slugify

# "C.A." arrives as `c_a`, "S.R.L." as `s_r_l`, "Cía. Anónima" is rare enough to be typed.
_LEGAL_SUFFIX = re.compile(r"_(?:c_?a|s_?a|s_?r_?l|r_?l)$")


def _key(name: str) -> str:
    return _LEGAL_SUFFIX.sub("", slugify(name, max_length=200))


def match_supplier(read: str, names: Mapping[str, str]) -> str | None:
    """The catalog code whose name is the one read, or None when none or several fit."""
    wanted = _key(read)
    if not wanted:
        return None
    found = [code for code, name in names.items() if wanted in (_key(name), _key(code))]
    return found[0] if len(found) == 1 else None

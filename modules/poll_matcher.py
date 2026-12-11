"""Choose an attendance option, or refuse. When in doubt, do not vote."""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from utils.text_normalizer import normalize

# Words that negate or hedge an option that still contains the keyword.
NEGATIONS = {"غیر", "نه", "نا", "عدم", "not", "no"}
HEDGES = {"شاید", "احتمالا", "احتمال", "اگر", "maybe"}
NEGATIVE_PREFIXES = ("نیست", "نمی", "نخواه", "نخوا", "نباش", "نبود", "نشد")
SUFFIXES = ("", "م", "یم", "ی", "ید", "ند", "ام", "ین")


@dataclass
class Match:
    result: str  # "match" | "none" | "ambiguous"
    index: Optional[int] = None


def _qualifies(option: str, keyword: str) -> bool:
    words = option.split()
    if any(w in NEGATIONS or w in HEDGES or w.startswith(NEGATIVE_PREFIXES) for w in words):
        return False
    head, *tail = keyword.split()
    allowed = {head + s for s in SUFFIXES}
    return any(w in allowed and words[i + 1:i + 1 + len(tail)] == tail for i, w in enumerate(words))


def match_option(options: List[str], keyword: str) -> Match:
    keyword = normalize(keyword)
    if not keyword:
        return Match("none")
    cleaned = [normalize(o) for o in options]
    exact = [i for i, o in enumerate(cleaned) if o == keyword]
    if len(exact) == 1:
        return Match("match", exact[0])
    if exact:
        return Match("ambiguous")
    found = [i for i, o in enumerate(cleaned) if _qualifies(o, keyword)]
    if not found:
        return Match("none")
    shortest = min(len(cleaned[i]) for i in found)
    best = [i for i in found if len(cleaned[i]) == shortest]
    return Match("match", best[0]) if len(best) == 1 else Match("ambiguous")

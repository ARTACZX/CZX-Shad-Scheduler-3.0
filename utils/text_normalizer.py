"""Persian/Arabic text normalization for comparisons (never for sending)."""
from __future__ import annotations

import re
import unicodedata

from .persian import normalize_digits

_CHARS = str.maketrans({"ي": "ی", "ى": "ی", "ئ": "ی", "ك": "ک", "ة": "ه", "ۀ": "ه",
                        "أ": "ا", "إ": "ا", "ٱ": "ا", "ؤ": "و", "ـ": None,
                        "\u200c": " ", "\u200d": None, "\u200e": None, "\u200f": None})
_DIACRITICS = re.compile(r"[\u064b-\u065f\u0670]")


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", str(text)).translate(_CHARS)
    text = _DIACRITICS.sub("", normalize_digits(text))
    text = re.sub(r"[^\w\s]", " ", text)  # punctuation and emoji
    return " ".join(text.split()).casefold()

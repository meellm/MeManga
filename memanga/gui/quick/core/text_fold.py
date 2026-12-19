"""Text folded for "contains" filters on user text: case, accents and the
Turkish dotted and dotless i do not matter, so "istanbul" finds
"İstanbul" and "ISTANBUL", "ısı" finds "ISI" and "cafe" finds "Café".
Sorting is not changed by this. No Qt.

``str.lower`` alone fails here: "İ".lower() is "i" followed by a
combining dot, which "i" does not contain. The text is decomposed
(NFKD), the combining marks are dropped, the case is folded, then the
dotless "ı" is read as "i".
"""

from __future__ import annotations

import unicodedata


def fold(text: str) -> str:
    """``text`` without case, accents or the dotted / dotless i
    difference."""
    decomposed = unicodedata.normalize("NFKD", str(text or ""))
    bare = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return bare.casefold().replace("ı", "i")

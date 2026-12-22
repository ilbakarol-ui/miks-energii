"""Polska odmiana w tekstach dla użytkowniczki (B-20261220-3)."""
from __future__ import annotations


def doby(n: int) -> str:
    """1 doba, 2–4 doby (nie 12–14), 0 i 5+ dób."""
    n = int(n)
    if n == 1:
        return "1 doba"
    return f"{n} doby" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else f"{n} dób"

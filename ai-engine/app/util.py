"""Small numeric helpers shared across the engine."""
from __future__ import annotations

import math
from typing import Iterable, Sequence


def ok(x) -> bool:
    return x is not None and isinstance(x, (int, float)) and not (isinstance(x, float) and math.isnan(x))


def vals(seq: Iterable) -> list[float]:
    return [float(x) for x in (seq or []) if ok(x)]


def last(seq: Sequence, k: int = 1):
    v = [x for x in (seq or [])]
    return v[-k] if len(v) >= k else None


def last_ok(seq: Sequence):
    for x in reversed(list(seq or [])):
        if ok(x):
            return x
    return None


def mean(seq) -> float | None:
    v = vals(seq)
    return sum(v) / len(v) if v else None


def stdev(seq) -> float | None:
    v = vals(seq)
    if len(v) < 2:
        return None
    m = sum(v) / len(v)
    return math.sqrt(sum((x - m) ** 2 for x in v) / (len(v) - 1))


def cagr(series: Sequence, years: int):
    s = list(series or [])
    if len(s) < years + 1:
        return None
    a, b = s[-1 - years], s[-1]
    if not ok(a) or not ok(b) or a <= 0 or b <= 0:
        return None
    return (b / a) ** (1 / years) - 1


def yoy(series: Sequence) -> list:
    s = list(series or [])
    return [((b / a) - 1) if ok(a) and ok(b) and a > 0 else None for a, b in zip(s, s[1:])]


def div(a, b):
    return a / b if ok(a) and ok(b) and b != 0 else None


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def scale(x, bad, good) -> float | None:
    """Map x onto 0..100 where `bad` -> 0 and `good` -> 100 (either direction)."""
    if not ok(x):
        return None
    t = (x - bad) / (good - bad) if good != bad else 0
    return clamp(t * 100, 0, 100)


def wavg(pairs: Iterable[tuple]) -> float | None:
    """Weighted mean of (score, weight) pairs ignoring None scores."""
    num = den = 0.0
    for s, w in pairs:
        if ok(s):
            num += s * w
            den += w
    return num / den if den else None


def r(x, d=2):
    return round(x, d) if ok(x) else None


def pct(x, d=1):
    return round(x * 100, d) if ok(x) else None


def slope(seq) -> float | None:
    """OLS slope per period of the non-missing tail."""
    pts = [(i, float(x)) for i, x in enumerate(seq or []) if ok(x)]
    if len(pts) < 3:
        return None
    n = len(pts)
    mx = sum(p[0] for p in pts) / n
    my = sum(p[1] for p in pts) / n
    den = sum((p[0] - mx) ** 2 for p in pts)
    return sum((p[0] - mx) * (p[1] - my) for p in pts) / den if den else None

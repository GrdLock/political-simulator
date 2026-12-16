"""Seeded vacancy schedule. Streams carry no country id: the same seats open in the same months in every country, and
the n-th appointee to a seat has the same age everywhere. (A seat that is empty in its scheduled month is skipped.)"""

from ..common.rng import rng_for

HORIZON_MONTHS = 600


def vacancy_months(seed: int, seat: int) -> list[tuple[int, str]]:
    """[(month, 'retirement' | 'death')] for one seat, ascending."""
    rng = rng_for(seed, f"court.vacancy.{seat}", 0)
    out: list[tuple[int, str]] = []
    m = int(rng.integers(30, 420))
    while m < HORIZON_MONTHS:
        out.append((m, "death" if rng.random() < 0.3 else "retirement"))
        m += int(rng.integers(36, 300))
    return out


def vacancy_at(seed: int, seat: int, month: int) -> str | None:
    for m, reason in vacancy_months(seed, seat):
        if m == month:
            return reason
    return None


def appointee_age(seed: int, seat: int, ordinal: int) -> int:
    """Age at nomination of the `ordinal`-th person (0-based) to hold the seat."""
    return int(rng_for(seed, f"court.age.{seat}.{ordinal}", 0).integers(46, 65))

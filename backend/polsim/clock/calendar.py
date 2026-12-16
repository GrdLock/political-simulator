"""Month arithmetic. Month 0 = 1 January of start_year (before anything happened); month m >= 1 is the m-th calendar
month (1 = January of year 1). The date of month m >= 1 is its last day, i.e. 'the state as of the end of month m'."""

import calendar as _cal
from datetime import date


def month_of_year(month: int) -> int:
    """1-12 for month >= 1."""
    return (month - 1) % 12 + 1


def sim_year_index(month: int) -> int:
    return (month - 1) // 12


def sim_date(start_year: int, month: int) -> str:
    if month <= 0:
        return date(start_year, 1, 1).isoformat()
    idx = month - 1
    y, mo = start_year + idx // 12, idx % 12 + 1
    return date(y, mo, _cal.monthrange(y, mo)[1]).isoformat()

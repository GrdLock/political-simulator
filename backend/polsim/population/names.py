"""Name generation from the pools in data/personas/. Randomness only through the generator passed in."""

from functools import lru_cache
from typing import Any

import numpy as np

from ..config import DATA, read_yaml

PERSONA_DIR = DATA / "personas"


@lru_cache(maxsize=1)
def politician_pools() -> dict[str, Any]:
    return read_yaml(PERSONA_DIR / "politician_names.yaml")


@lru_cache(maxsize=1)
def citizen_pools() -> dict[str, Any]:
    return read_yaml(PERSONA_DIR / "citizens.yaml")


def make_name(rng: np.random.Generator, sex: str | None = None) -> str:
    """'First Last' for a politician or official. sex: 'male', 'female' or None (drawn 50/50)."""
    pools = politician_pools()
    if sex is None:
        sex = "male" if rng.random() < 0.5 else "female"
    if sex not in ("male", "female"):
        raise ValueError(f"sex must be 'male' or 'female', got {sex!r}")
    firsts: list[str] = pools["first_names"][sex]
    lasts: list[str] = pools["surnames"]
    return f"{firsts[int(rng.integers(len(firsts)))]} {lasts[int(rng.integers(len(lasts)))]}"


def make_citizen_name(rng: np.random.Generator, sex: str, age: int, group: str) -> str:
    """Citizen name matching sex, birth cohort (from age) and a surname group (white, black, hispanic, asian, other)."""
    pools = citizen_pools()
    cohort = "older" if age >= 60 else "middle" if age >= 35 else "younger"
    firsts: list[str] = pools["first_names"][sex][cohort]
    lasts: list[str] = pools["surnames"][group]
    return f"{firsts[int(rng.integers(len(firsts)))]} {lasts[int(rng.integers(len(lasts)))]}"

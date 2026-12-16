"""Columnar household table. Python-only (not exported to TypeScript)."""

import io
from dataclasses import dataclass, fields, replace

import numpy as np

from .people import Household

SECTORS = (
    "services", "professional", "manufacturing", "construction",
    "health_education", "retail_hospitality", "energy_agriculture", "public",
)
EDUCATION = ("no_diploma", "high_school", "some_college", "bachelors", "graduate")
LEANS = ("R", "D", "L", "I")
EMPLOYED, UNEMPLOYED, OUT_OF_LF = 0, 1, 2


@dataclass
class HouseholdFrame:
    """One row per statistical household; all arrays share length n. Money in constant baseline dollars / year."""

    market_income: np.ndarray  # float64: earnings + capital income before tax/transfers
    net_income: np.ndarray  # float64: after tax and transfers
    wage_potential: np.ndarray  # float64: earnings if employed
    wealth: np.ndarray  # float64
    health: np.ndarray  # float32 0..1
    employment: np.ndarray  # int8: EMPLOYED / UNEMPLOYED / OUT_OF_LF
    sector: np.ndarray  # int8 index into SECTORS
    age: np.ndarray  # int16: head of household
    education: np.ndarray  # int8 index into EDUCATION
    insured: np.ndarray  # bool
    region: np.ndarray  # int8 0..7
    urban: np.ndarray  # int8 0 rural, 1 suburban, 2 urban
    size: np.ndarray  # int8
    lean: np.ndarray  # int8 index into LEANS
    crime_victim: np.ndarray  # bool: this month

    def __len__(self) -> int:
        return len(self.market_income)

    def copy(self) -> "HouseholdFrame":
        return replace(self, **{f.name: getattr(self, f.name).copy() for f in fields(self)})

    def to_bytes(self) -> bytes:
        buf = io.BytesIO()
        np.savez_compressed(buf, **{f.name: getattr(self, f.name) for f in fields(self)})  # type: ignore[arg-type]
        return buf.getvalue()

    @classmethod
    def from_bytes(cls, raw: bytes) -> "HouseholdFrame":
        with np.load(io.BytesIO(raw)) as z:
            return cls(**{f.name: z[f.name] for f in fields(cls)})

    def row(self, i: int) -> Household:
        kinds = ("employed", "unemployed", "out_of_labor_force")
        return Household(
            id=i, income=float(self.net_income[i]), employment=kinds[int(self.employment[i])],
            sector=SECTORS[int(self.sector[i])], age_profile=int(self.age[i]),
            health_status=float(self.health[i]), insured=bool(self.insured[i]),
            region=int(self.region[i]), size=int(self.size[i]), wealth=float(self.wealth[i]),
        )

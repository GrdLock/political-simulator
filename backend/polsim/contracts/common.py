"""Shared primitive types."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

CountryId = Literal["R", "D", "L"]
PartyId = Literal["R", "D", "L"]
VoterLean = Literal["R", "D", "L", "I"]
COUNTRIES: tuple[CountryId, ...] = ("R", "D", "L")

Chamber = Literal["house", "senate"]
VoteChoice = Literal["yea", "nay", "abstain"]
LeverValue = bool | float | str

Domain = Literal[
    "taxes", "spending", "healthcare", "minimum_wage", "labor", "business_regulation",
    "environment_energy", "housing_zoning", "education", "safety_net", "criminal_justice",
    "guns", "monetary", "civil_liberties", "government_structure",
    "trade", "immigration", "foreign_policy",
]
"""The last three exist only in the `connected` world mode."""

WorldMode = Literal["isolated", "connected"]
"""isolated: closed economies, no contact. connected: trade, migration and an outside world."""

MetricCategory = Literal[
    "economy", "health", "wellbeing", "safety", "opportunity", "freedom", "sustainability", "context"
]

IdeologyAxis = Literal["market", "austerity", "tradition", "authority", "green"]
"""Signed axes in [-1, 1]:
market     + less intervention in markets      - more intervention
austerity  + lower spending / debt             - higher spending
tradition  + traditional social policy         - progressive social policy
authority  + stronger state enforcement power  - stronger individual liberty from the state
green      + environmental priority            - energy/industry priority
"""


class Contract(BaseModel):
    """Base for all contracts. Unknown fields are rejected so drift is caught early."""

    model_config = ConfigDict(extra="forbid", json_schema_serialization_defaults_required=True)

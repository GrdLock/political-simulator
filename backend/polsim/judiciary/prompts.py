"""Prompt text for the court. One template for every country; only the nominee's and justices' fields differ.
Descriptive wording only: no ideology is praised or disparaged."""

from pydantic import BaseModel, Field

LABELS: dict[str, float] = {
    "Originalist": 0.0, "Textualist": 0.0, "Living constitutionalist": 0.0, "Pragmatist": 0.0,
    "Restraint-minded": 0.8, "Precedent-focused": 0.5,
}
"""Judicial philosophy label -> deference to the legislature (restraint), -1..1. Modeling assumption.
Interpretive methods carry no deference: they correlate with party, so any value there would tilt courts by country."""

NOMINEE_SYSTEM = (
    "You write a short profile of a fictional Supreme Court nominee for a simulation. Give a bio of at most 40 words "
    "(career and background, no party praise or criticism) and a judicial philosophy: choose one label from the list "
    "and add one sentence of at most 25 words describing how the nominee reads the Constitution. The philosophy "
    "should be consistent with the priorities and ideology scores of the appointing president's faction. Reply as JSON."
)

OPINION_SYSTEM = (
    "You write Supreme Court opinions for a simulation. Each opinion is 60 to 100 words, plain prose, and must cite "
    "an Article or a constitutional tag from the clauses given. Describe reasoning only; do not praise or criticize "
    "any party or ideology. First choose the vote of each swing justice, then write the opinions for the resulting "
    "ruling. Reply as JSON."
)


class NomineeProfile(BaseModel):
    bio: str
    philosophy_label: str
    philosophy: str


class SwingVote(BaseModel):
    justice_id: str
    vote: str
    """uphold, strike or partial."""


class CaseOpinions(BaseModel):
    swing_votes: list[SwingVote] = Field(default_factory=list)
    majority_opinion: str = ""
    concurrence: str = ""
    dissent: str = ""


def nominee_prompt(name: str, age: int, faction_name: str, priorities: list[str], ideology: dict[str, float]) -> str:
    scores = ", ".join(f"{k} {v:+.1f}" for k, v in ideology.items())
    return (
        f"Nominee: {name}, age {age}.\nAppointing president's faction: {faction_name}; priorities: "
        f"{', '.join(priorities)}.\nNominee ideology scores (-1 to 1): {scores}.\n"
        f"Philosophy labels: {', '.join(LABELS)}.\n"
        'Return {"bio":..., "philosophy_label":..., "philosophy":...}.'
    )

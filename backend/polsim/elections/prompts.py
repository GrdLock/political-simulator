"""Prompt text for elections. One template for every country; only party, faction and persona fields vary.
Wording is descriptive and avoids praising or disparaging any ideology."""

from pydantic import BaseModel, Field

PITCH_SYSTEM = (
    "You write short campaign statements for candidates in a simulated national election. Each candidate gets one "
    "statement of at most 35 words in the first person. An incumbent describes their record using the facts given. "
    "A challenger describes shortcomings of the current record using the facts given. Use only the facts provided. "
    "Do not praise or insult any party or ideology. Reply as JSON."
)


class Pitch(BaseModel):
    key: str
    text: str


class Pitches(BaseModel):
    pitches: list[Pitch] = Field(default_factory=list)


def pitch_prompt(office: str, facts: str, candidates: list[str]) -> str:
    return (
        f"Office: {office}\nRecord facts (change since the start of the period):\n{facts}\n"
        "Candidates (key | description):\n" + "\n".join(candidates) +
        '\nReturn {"pitches":[{"key":..., "text":...}]} with one entry per candidate key.'
    )

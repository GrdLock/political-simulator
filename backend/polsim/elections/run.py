"""November elections.

Calendar (config/sim.yaml): House every 2 sim-years (years 2, 4, ...), one Senate class every 2 years (class 1 in
year 2, class 2 in year 4, class 3 in year 6, ...), President every 4 years (years 4, 8, ...), two-term presidential
limit, and the `gov_term_limit_years` lever for Congress. Winners take office in January (terms.begin_terms).

Locked mode: each race is a primary between factions of the governing party (the incumbent, if running, and
challengers from other or the same factions); the general election returns the same winners. Open mode: one candidate
per party (R, D, L) in every race with plurality rules.

Result per race = 50% statistical electorate + 50% persona ballots (agents.citizens.cast_ballots, weighted by
Citizen.weight) in the contests that use personas (the presidency and 3-5 sampled competitive House/Senate races);
every other race is purely statistical. See electorate.py for the statistical model and the turnout formula.
"""

from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np

from ..clock import activity
from ..clock.calendar import month_of_year, sim_year_index
from ..contracts.common import CountryId
from ..contracts.institutions import ElectionResult, RaceResult
from ..contracts.interfaces import SimContext
from ..contracts.metrics import Faction
from ..contracts.people import DistrictProfile, Politician
from ..contracts.world import CountryState
from ..population.parties import governing_party, single_party, starting_mix
from . import deps
from .electorate import (
    Candidate,
    Climate,
    coordinate,
    district_lean,
    general_shares,
    issue_fit,
    local_fit,
    national_mood,
    primary_shares,
    turnout,
    verdict,
    weighted_lean,
    zscores,
)
from .founding import draw_interests
from .prompts import PITCH_SYSTEM, Pitches, pitch_prompt
from .scandals import apply_scandals
from .util import (
    AXES,
    PRESIDENT_SEAT,
    VICE_PRESIDENT_SEAT,
    clip,
    district_axes,
    faction_balance,
    mean_profile,
    next_politician_id,
    party_factions,
    region_name,
    urban_bucket,
)

PERSONA_WEIGHT = 0.5
SAMPLED_CONTESTS = (3, 5)
PARTIES = ("R", "D", "L")


@dataclass
class Race:
    seat: str
    kind: str
    district: DistrictProfile
    holder: Politician | None
    cands: list[Candidate]
    senate_class: int | None = None
    stat: dict[str, float] = field(default_factory=dict)
    final: dict[str, float] = field(default_factory=dict)
    persona: dict[str, float] | None = None

    def winner(self) -> Candidate:
        key = max(sorted(self.final), key=lambda k: self.final[k])
        return next(c for c in self.cands if c.key == key)

    def margin(self) -> float:
        s = sorted(self.stat.values(), reverse=True)
        return s[0] - s[1] if len(s) > 1 else 1.0


class _Env:
    def __init__(self, ctx: SimContext, c: CountryId):
        self.ctx = ctx
        self.c: CountryId = c
        self.cs: CountryState = ctx.country(c)
        self.rng = ctx.rng(f"elections.{c}")
        self.locked = single_party(ctx.config)
        sim = ctx.static.sim
        self.max_terms = int(sim.get("elections", {}).get("president_max_terms", 2))
        self.levers = {k: float(v) for k, v in self.cs.levers.items() if not isinstance(v, str)}
        baseline = starting_mix(ctx.static, ctx.config, c)
        self.baseline_lean = baseline
        lean = weighted_lean(ctx.frames.get(c), self.levers.get("lib_voting_access", 50.0), baseline)
        self.factions: dict[str, list[Faction]] = {p: party_factions(ctx.static, p) for p in PARTIES}
        pool = self.factions[self.cs.label_party] if self.locked else [f for p in PARTIES for f in self.factions[p]]
        self.climate = Climate(
            mood=national_mood(self.cs, ctx.month), fit=issue_fit(pool, list(self.cs.citizens.values())), lean=lean,
            gov_party=governing_party(self.cs), levers=self.levers,
            party_mean={
                p: {k: sum(f.ideology[k] * f.initial_share for f in fs) / sum(f.initial_share for f in fs) for k in AXES}
                for p, fs in self.factions.items() if fs
            },
            prior={
                f.id: 0.4 * float(np.log(max(f.initial_share, 1e-3) * len(self.factions[f.party]))) for f in pool
            },
        )
        self.fit_z = zscores(self.climate.fit)
        self.pres_year = False

    # ------------------------------------------------------------ people
    def eligible(self, p: Politician) -> bool:
        if p.role == "president":
            return p.terms_served < self.max_terms
        lim = self.levers.get("gov_term_limit_years", 0.0)
        if lim > 0 and p.role in ("representative", "senator"):
            return (p.terms_served + 1) * (6 if p.role == "senator" else 2) <= lim
        return True

    def runs(self, p: Politician) -> bool:
        if not self.eligible(p):
            return False
        prob = 0.92 - 0.03 * max(p.age - 65, 0) - (0.15 if p.approval < 35 else 0.0)
        return float(self.rng.random()) < clip(prob, 0.3, 0.97)

    def pick_faction(self, party: str, district: DistrictProfile, avoid: str | None = None) -> Faction:
        facs = self.factions[party]
        axes = district_axes(district)
        mean = self.climate.party_mean.get(party, {})
        w = np.array([
            f.initial_share * np.exp(0.6 * local_fit(f.ideology, mean, axes) + 0.3 * self.fit_z.get(f.id, 0.0))
            * (0.6 if f.id == avoid else 1.0)
            for f in facs
        ])
        return facs[int(self.rng.choice(len(facs), p=w / w.sum()))]

    def new_candidate(self, key: str, party: str, district: DistrictProfile, avoid: str | None = None) -> Candidate:
        from ..population.names import make_name

        f = self.pick_faction(party, district, avoid)
        sex = "male" if self.rng.random() < 0.5 else "female"
        ideology = {k: round(clip(f.ideology[k] + 0.15 * float(self.rng.standard_normal()), -1.0, 1.0), 3) for k in AXES}
        return Candidate(
            key=key, name=make_name(self.rng, sex), party=party, faction=f.id, age=int(self.rng.integers(38, 68)),
            ideology=ideology, ambition=float(self.rng.beta(2.0, 2.0)), approval=50.0,
        )

    def from_politician(self, p: Politician, *, incumbent: bool) -> Candidate:
        return Candidate(
            key=p.id, name=p.name, party=p.party, faction=p.faction, age=p.age, ideology=dict(p.ideology_vector),
            ambition=p.ambition, approval=p.approval, person_id=p.id, incumbent=incumbent,
        )

    # ------------------------------------------------------------ races
    def seat_race(self, holder: Politician, kind: str, senate_class: int | None) -> Race:
        d = holder.district_profile
        runs = self.runs(holder)
        cands: list[Candidate] = []
        if self.locked:
            party = self.cs.label_party
            if runs:
                cands.append(self.from_politician(holder, incumbent=True))
                n_chal = 2 if self.rng.random() < 0.35 else 1
            else:
                n_chal = 3
            taken: list[str] = []
            for i in range(n_chal):
                c = self.new_candidate(f"new-{i + 1}", party, d, avoid=holder.faction if i == 0 else taken[-1])
                taken.append(c.faction)
                cands.append(c)
        else:
            for p in PARTIES:
                if p == holder.party and runs:
                    cands.append(self.from_politician(holder, incumbent=True))
                else:
                    cands.append(self.new_candidate(f"new-{p}", p, d, avoid=holder.faction if p == holder.party else None))
        return Race(seat=d.name, kind=kind, district=d, holder=holder, cands=cands, senate_class=senate_class)

    def president_race(self, president: Politician, national: DistrictProfile) -> Race:
        cs = self.cs
        vp = cs.politicians.get(cs.institutions.vice_president_id or "")
        runs = self.runs(president)
        cands: list[Candidate] = []
        if self.locked:
            party = cs.label_party
            if runs:
                cands.append(self.from_politician(president, incumbent=True))
                n_chal = 2
            else:
                n_chal = 2
                if vp is not None and float(self.rng.random()) < 0.7:
                    cands.append(self.from_politician(vp, incumbent=False))
                else:
                    n_chal = 3
            taken = president.faction
            for i in range(n_chal):
                c = self.new_candidate(f"new-{i + 1}", party, national, avoid=taken)
                taken = c.faction
                cands.append(c)
        else:
            for p in PARTIES:
                if p == president.party and runs:
                    cands.append(self.from_politician(president, incumbent=True))
                elif p == president.party and vp is not None and vp.party == p and float(self.rng.random()) < 0.7:
                    cands.append(self.from_politician(vp, incumbent=False))
                else:
                    cands.append(self.new_candidate(f"new-{p}", p, national, avoid=president.faction if p == president.party else None))
        return Race(seat=PRESIDENT_SEAT, kind="president", district=national, holder=president, cands=cands)

    # ------------------------------------------------------------ statistics
    def stat_shares(self, r: Race) -> None:
        cl = self.climate
        national = cl.mood if self.locked else verdict(cl.mood)
        mood = national if r.kind == "president" else clip(0.85 * national + (0.0 if self.pres_year else 0.12), -1.0, 1.0)
        if self.locked:
            r.stat = primary_shares(r.cands, cl, r.district, mood, self.rng, open_seat_bonus=0.0)
        else:
            lean = cl.lean if r.kind == "president" else district_lean(r.district, cl.lean, self.baseline_lean)
            r.stat = general_shares(r.cands, lean, cl.gov_party, mood, cl.fit, self.rng)

    def label(self, cand: Candidate) -> str:
        f = self.ctx.static.factions.get(cand.faction)
        short = f.short if f else cand.faction
        return f"{cand.name} ({short})" if self.locked else f"{cand.party}: {cand.name}"

    def describe(self, cand: Candidate) -> str:
        f = self.ctx.static.factions.get(cand.faction)
        party = self.ctx.static.sim.get("countries", {}).get(cand.party, {}).get("party_name", cand.party)
        text = f"{cand.name}, age {cand.age}, {party}"
        if f:
            text += f", {f.name}; priorities: {', '.join(f.priorities[:3])}"
        if cand.incumbent:
            text += "; current officeholder"
        if cand.pitch:
            text += f". Campaign statement: {cand.pitch}"
        return text

    # ------------------------------------------------------------ record facts
    def record_lines(self) -> tuple[list[str], list[str]]:
        """Scored metrics sorted by their normalized change since the baseline: (best three, worst three)."""
        st = self.ctx.static
        base = st.baseline_metrics
        rows = []
        for mid, md in st.metrics.items():
            if not md.scored or mid not in self.cs.metrics or mid not in base:
                continue
            sign = 1.0 if md.higher_is_better else -1.0
            z = sign * (self.cs.metrics[mid] - base[mid]) / md.normalization.scale
            line = f"{md.name}: {base[mid]:.{md.decimals}f} to {self.cs.metrics[mid]:.{md.decimals}f} {md.unit}".strip()
            rows.append((z, mid, line))
        rows.sort(key=lambda t: (-t[0], t[1]))
        best = [r[2] for r in rows[:3] if r[0] > 0.02]
        worst = [r[2] for r in reversed(rows[-3:]) if r[0] < -0.02]
        return best, worst


def _fallback_pitch(env: _Env, cand: Candidate, best: list[str], worst: list[str]) -> str:
    gov = cand.incumbent or (not env.locked and cand.party == env.climate.gov_party)
    if gov:
        facts = "My record: " + "; ".join(best[:2]) + ". " if best else ""
        return facts + "I ask voters to continue on this path."
    facts = "The record falls short: " + "; ".join(worst[:2]) + ". " if worst else ""
    return facts + "I offer a different approach."


async def _write_pitches(env: _Env, race: Race) -> None:
    ctx = env.ctx
    best, worst = env.record_lines()
    fb = {c.key: _fallback_pitch(env, c, best, worst) for c in race.cands}

    def fallback() -> Pitches:
        from .prompts import Pitch

        return Pitches(pitches=[Pitch(key=k, text=t) for k, t in fb.items()])

    def validate(out: Pitches) -> list[str]:
        keys = {p.key for p in out.pitches}
        errs = [f"missing key {k}" for k in fb if k not in keys]
        errs += [f"{p.key}: over 45 words" for p in out.pitches if len(p.text.split()) > 45]
        return errs

    facts = "Improved most: " + ("; ".join(best) or "none") + "\nDeclined most: " + ("; ".join(worst) or "none")
    lines = [f"{c.key} | {env.describe(c)}" for c in race.cands]
    async with activity.activity(f"{env.cs.name}: campaign statements"):
        out = await ctx.llm.complete(
            "president", country=env.c, month=ctx.month, system=PITCH_SYSTEM,
            prompt=pitch_prompt("President", facts, lines), schema=Pitches, fallback=fallback, validate=validate,
        )
    got = {p.key: p.text.strip() for p in out.pitches}
    for c in race.cands:
        t = got.get(c.key, "")
        c.pitch = t if t and len(t.split()) <= 45 else fb[c.key]


def _persona_shares(env: _Env, race: Race, ballots: dict[str, str]) -> dict[str, float] | None:
    keys = {c.key for c in race.cands}
    acc: dict[str, float] = defaultdict(float)
    region = region_name(race.district.region)
    bucket = urban_bucket(race.district.urban_share)
    for cid, key in ballots.items():
        cit = env.cs.citizens.get(cid)
        if cit is None or key not in keys:
            continue
        w = cit.weight
        if env.locked:
            w *= {env.cs.label_party: 1.0, "I": 0.25}.get(cit.party_id, 0.0)
        if race.kind != "president":
            w *= 1.0 + (1.0 if cit.demographics.get("region") == region else 0.0)
            w *= 1.0 + (0.5 if cit.demographics.get("urbanicity") == bucket else 0.0)
        acc[key] += w
    tot = sum(acc.values())
    if tot <= 0:
        return None
    return {k: acc.get(k, 0.0) / tot for k in keys}


def refresh_approvals(env: _Env) -> None:
    """Politicians' approval tracks the national approval metric with personal noise (smaller for the executive)."""
    nat = float(env.cs.metrics.get("approval", 50.0))
    for pid in sorted(env.cs.politicians):
        p = env.cs.politicians[pid]
        if p.role == "former":
            continue
        top = p.role in ("president", "vice_president")
        w, sd = (0.7, 1.5) if top else (0.5, 5.0)
        p.approval = round(clip((1 - w) * p.approval + w * (nat + float(env.rng.normal(0.0, sd))), 5.0, 95.0), 1)


def _materialize(env: _Env, race: Race, cand: Candidate, changed: dict[str, Politician]) -> Politician:
    """Winner as a Politician. Challengers are stored with role 'former' until begin_terms swears them in."""
    cs = env.cs
    if cand.person_id and cand.person_id in cs.politicians:
        return cs.politicians[cand.person_id]
    p = Politician(
        id=next_politician_id(cs, env.c), country=env.c, name=cand.name, role="former", party=cand.party,  # type: ignore[arg-type]
        faction=cand.faction, district_profile=race.district, ideology_vector=cand.ideology,
        ambition=round(cand.ambition, 2), approval=round(cand.approval, 1), age=cand.age,
        bio=f"Age {cand.age}; won the race for {race.seat}.", interests=draw_interests(env.rng, race.district),
        memory_summary="Elected as a challenger.", senate_class=race.senate_class, term_ends_month=None, terms_served=0,
    )
    cs.politicians[p.id] = p
    changed[p.id] = p
    return p


def _race_result(env: _Env, race: Race, winner: Politician, shares: dict[str, float]) -> RaceResult:
    labels = {c.key: env.label(c) for c in race.cands}
    inc = next((c for c in race.cands if c.incumbent), None)
    return RaceResult(
        seat=race.seat, winner_id=winner.id, winner_name=winner.name, winner_party=winner.party,
        winner_faction=winner.faction, vote_shares={labels[k]: round(v, 4) for k, v in sorted(shares.items())},
        incumbent_won=None if inc is None else winner.id == inc.person_id,
    )


def _bucket(env: _Env, party: str, faction: str) -> str:
    return faction if env.locked else party


async def run_elections(ctx: SimContext, c: CountryId) -> None:
    apply_scandals(ctx, c)
    cal = ctx.static.sim.get("calendar", {})
    if month_of_year(ctx.month) != int(cal.get("election_month", 11)):
        return
    cs = ctx.country(c)
    if not cs.politicians or any(e.month == ctx.month for e in cs.elections):
        return
    el = ctx.static.sim.get("elections", {})
    year = sim_year_index(ctx.month) + 1
    house_years = int(el.get("house_years", 2))
    do_house = year % house_years == 0
    klass = (year // house_years - 1) % 3 + 1
    do_pres = year % int(el.get("president_years", 4)) == 0
    if not (do_house or do_pres):
        return

    env = _Env(ctx, c)
    env.pres_year = do_pres
    refresh_approvals(env)
    changed: dict[str, Politician] = {}

    races: dict[str, list[Race]] = {"house": [], "senate": [], "president": []}
    if do_house:
        for p in sorted(cs.politicians.values(), key=lambda p: p.id):
            if p.role == "representative":
                races["house"].append(env.seat_race(p, "house", None))
            elif p.role == "senator" and p.senate_class == klass:
                races["senate"].append(env.seat_race(p, "senate", klass))
    if do_pres and cs.institutions.president_id in cs.politicians:
        house_profiles = [p.district_profile for p in cs.politicians.values() if p.role == "representative"]
        national = mean_profile(house_profiles or [cs.politicians[cs.institutions.president_id].district_profile], "National")  # type: ignore[index]
        races["president"].append(env.president_race(cs.politicians[cs.institutions.president_id or ""], national))
    allr = [r for rs in races.values() for r in rs]
    for r in allr:
        env.stat_shares(r)

    # persona contests: the presidency and 3-5 sampled competitive legislative races
    persona_races: list[Race] = list(races["president"])
    if races["president"]:
        await _write_pitches(env, races["president"][0])
    legislative = sorted((r for r in races["house"] + races["senate"]), key=lambda r: (r.margin(), r.seat))
    k = int(env.rng.integers(SAMPLED_CONTESTS[0], SAMPLED_CONTESTS[1] + 1))
    pool = legislative[: 2 * k]
    if pool:
        idx = sorted(int(i) for i in env.rng.choice(len(pool), size=min(k, len(pool)), replace=False))
        persona_races += [pool[i] for i in idx]
    if persona_races and cs.citizens:
        contests = {
            f"{c}-{ctx.month}-{r.seat}": r for r in persona_races
        }
        objs = [
            deps.make_contest(
                cid, f"{r.seat} ({'primary' if env.locked else 'general'})", {x.key: env.describe(x) for x in r.cands},
                {x.key: x.party for x in r.cands}, {x.key: x.ideology for x in r.cands},
            )
            for cid, r in contests.items()
        ]
        async with activity.activity(f"{cs.name}: citizens vote in {len(objs)} contests"):
            ballots: dict[str, dict[str, str]] = await deps.cast_ballots(ctx, c, objs)
        for cid, r in contests.items():
            r.persona = _persona_shares(env, r, ballots.get(cid, {}))
    for r in allr:
        if r.persona:
            r.final = {x.key: (1 - PERSONA_WEIGHT) * r.stat[x.key] + PERSONA_WEIGHT * r.persona.get(x.key, 0.0) for x in r.cands}
        else:
            r.final = dict(r.stat)
        if not env.locked:
            gov_key = next((x.key for x in r.cands if x.party == env.climate.gov_party), None)
            r.final = coordinate(r.final, gov_key, verdict(env.climate.mood))

    # competitiveness, turnout
    allm = [r.margin() for r in allr]
    competitiveness = float(np.mean([1.0 - m for m in allm])) if allm else 0.5
    trust = float(cs.metrics.get("trust_in_government", 40.0))
    general_turnout = turnout(env.levers, trust, competitiveness, do_pres)
    primary_turnout = round(0.55 * general_turnout, 4)

    results: list[ElectionResult] = []
    for kind in ("house", "senate", "president"):
        rs = races[kind]
        if not rs:
            continue
        results += _tally(env, kind, rs, general_turnout, primary_turnout, changed)
    for res in results:
        cs.elections.append(res)
    cs.factions_balance = faction_balance(cs)
    for res in results:
        ctx.emit("election.held", {"election": res}, c)
    for text, ref in _headlines(env, results):
        ctx.emit("headline", {"text": text, "kind": "election", "ref_id": ref}, c)
    changed.update({p.id: p for p in cs.politicians.values() if p.role != "former"})
    ctx.emit("politicians.updated", {"politicians": changed}, c)
    ctx.emit("institutions.updated", {"institutions": cs.institutions, "factions_balance": cs.factions_balance}, c)


def _counts(env: _Env, people: list[Politician]) -> dict[str, int]:
    out: dict[str, int] = defaultdict(int)
    for p in people:
        out[_bucket(env, p.party, p.faction)] += 1
    return dict(sorted(out.items()))


def _tally(
    env: _Env, kind: str, rs: list[Race], general_turnout: float, primary_turnout: float, changed: dict[str, Politician]
) -> list[ElectionResult]:
    cs, ctx = env.cs, env.ctx
    month = ctx.month
    winners: list[tuple[Race, Candidate, Politician]] = []
    for r in rs:
        cand = r.winner()
        winners.append((r, cand, _materialize(env, r, cand, changed)))
    race_results = [_race_result(env, r, w, r.final) for r, _, w in winners]
    if kind == "president":
        race, cand, win = winners[0]
        vp = _vice_president(env, race, cand, win, changed)
        race_results.append(
            RaceResult(
                seat=VICE_PRESIDENT_SEAT, winner_id=vp.id, winner_name=vp.name, winner_party=vp.party,
                winner_faction=vp.faction, vote_shares={env.label(cand): round(race.final[cand.key], 4)},
                incumbent_won=None,
            )
        )
        before = _counts(env, [cs.politicians[cs.institutions.president_id or ""]])
        after = _counts(env, [win])
    elif kind == "house":
        before = _counts(env, [p for p in cs.politicians.values() if p.role == "representative"])
        after = _counts(env, [w for _, _, w in winners])
    else:
        contested = {r.holder.id for r in rs if r.holder}
        rest = [p for p in cs.politicians.values() if p.role == "senator" and p.id not in contested]
        before = _counts(env, [p for p in cs.politicians.values() if p.role == "senator"])
        after = _counts(env, rest + [w for _, _, w in winners])
    vote: dict[str, float] = defaultdict(float)
    for r in rs:
        for cnd in r.cands:
            vote[_bucket(env, cnd.party, cnd.faction)] += r.final[cnd.key] / len(rs)
    popular = {k: round(v, 4) for k, v in sorted(vote.items())}
    incumbents = [x for x in race_results if x.incumbent_won is not None]
    held = sum(1 for x in incumbents if x.incumbent_won)
    detail = f"Incumbents returned: {held} of {len(incumbents)}." if incumbents else "Open seat."
    shift = {k: after.get(k, 0) - before.get(k, 0) for k in set(before) | set(after)}
    moved = sorted(((v, k) for k, v in shift.items() if v), reverse=True)
    if moved and kind != "president":
        names = {f.id: f.short for f in ctx.static.factions.values()}
        detail += " Seat change: " + ", ".join(f"{names.get(k, k)} {v:+d}" for v, k in moved) + "."
    if kind == "president":
        detail += " Campaign statements: " + " | ".join(f"{c.name}: {c.pitch}" for c in rs[0].cands if c.pitch)
    base = f"{kind}-{month}"
    out: list[ElectionResult] = []
    if env.locked:
        out.append(
            ElectionResult(
                id=f"{env.c}-el-{base}-primary", country=env.c, month=month, kind=kind,  # type: ignore[arg-type]
                phase="primary", turnout=primary_turnout, popular_vote=popular, seats_before=before, seats_after=after,
                races=race_results, summary=f"Faction primaries. {detail}",
            )
        )
        label = ctx.static.sim.get("countries", {}).get(cs.label_party, {}).get("party_name", cs.label_party)
        gen_races = [x.model_copy(update={"vote_shares": {label: 1.0}}) for x in race_results]
        seat_votes: dict[str, float] = defaultdict(float)
        for x in race_results:
            seat_votes[x.winner_faction] += 1.0
        tot = sum(seat_votes.values()) or 1.0
        out.append(
            ElectionResult(
                id=f"{env.c}-el-{base}-general", country=env.c, month=month, kind=kind,  # type: ignore[arg-type]
                phase="general", turnout=round(general_turnout, 4),
                popular_vote={k: round(v / tot, 4) for k, v in sorted(seat_votes.items())}, seats_before=before,
                seats_after=after, races=gen_races, summary="General election: the party label holds every seat.",
            )
        )
    else:
        out.append(
            ElectionResult(
                id=f"{env.c}-el-{base}-general", country=env.c, month=month, kind=kind,  # type: ignore[arg-type]
                phase="general", turnout=round(general_turnout, 4), popular_vote=popular, seats_before=before,
                seats_after=after, races=race_results, summary=f"Multi-party general election. {detail}",
            )
        )
    return out


def _vice_president(env: _Env, race: Race, cand: Candidate, win: Politician, changed: dict[str, Politician]) -> Politician:
    cs = env.cs
    sitting = cs.politicians.get(cs.institutions.vice_president_id or "")
    if sitting is not None and cand.incumbent and cand.person_id == (cs.institutions.president_id or ""):
        return sitting
    f_avoid = win.faction
    vc = env.new_candidate("vp", win.party, race.district, avoid=f_avoid)
    return _materialize(env, Race(seat=VICE_PRESIDENT_SEAT, kind="president", district=race.district, holder=None, cands=[vc]), vc, changed)


def _headlines(env: _Env, results: list[ElectionResult]) -> list[tuple[str, str | None]]:
    cs = env.cs
    out: list[tuple[str, str | None]] = []
    for res in results:
        if res.phase == "primary":
            continue
        if res.kind == "president":
            w = next(r for r in res.races if r.seat == PRESIDENT_SEAT)
            out.append((f"{w.winner_name} wins the presidency of {cs.name}; turnout {res.turnout:.0%}", res.id))
        else:
            inc = [r for r in res.races if r.incumbent_won is not None]
            held = sum(1 for r in inc if r.incumbent_won)
            out.append((
                f"{cs.name} {res.kind} elections: {held} of {len(inc)} incumbents return; turnout {res.turnout:.0%}", res.id
            ))
    return out


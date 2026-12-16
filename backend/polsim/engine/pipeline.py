"""Outcome engine: runs the modules in the frozen order each month and implements `OutcomeEngine`.

Order: education, macro, labor, prices, fiscal, distribution (population micro-simulation), health, crime,
environment, freedom, trust, wellbeing. Modules before fiscal see levers scaled by last month's spending cut
(balanced-budget rule / debt-crisis austerity); fiscal sees the raw levers and sets this month's cut, which the
downstream modules and the population then see. All randomness uses `ctx.rng(stream)`, so it is identical across
countries.
"""

import importlib
import math
from collections.abc import Mapping
from types import ModuleType

from ..common.levers import effective_levers
from ..common.params import ParamSet
from ..config import StaticData
from ..contracts.common import COUNTRIES, CountryId, LeverValue
from ..contracts.frame import HouseholdFrame
from ..contracts.interfaces import (
    CountryEconomy,
    GovernanceSignals,
    ModuleContext,
    PopulationModel,
    PopulationSignals,
)
from ..contracts.legislation import Law
from ..contracts.world import RunConfig, Shock
from . import security
from .modules import fiscal
from .util import adjust, baseline_lever_numbers

PRE_DISTRIBUTION = ("education", "macro", "labor", "prices", "fiscal")
POST_DISTRIBUTION = ("health", "crime", "environment", "freedom", "trust", "wellbeing")
DIST_METRICS = ("gini", "poverty_rate", "median_income", "top_decile_share")


def shock_intensity(schedule: list[Shock], month: int) -> dict[str, float]:
    """Sum over active shocks of effects[channel] * envelope. The envelope ramps up linearly over the first 20% of
    the duration, then decays linearly to 0 at the end (evaluated at mid-month)."""
    out: dict[str, float] = {}
    for s in schedule:
        if s.duration_months <= 0 or not s.start_month <= month < s.start_month + s.duration_months:
            continue
        u = (month - s.start_month + 0.5) / s.duration_months
        env = u / 0.2 if u < 0.2 else (1.0 - u) / 0.8
        for ch, peak in s.effects.items():
            out[ch] = out.get(ch, 0.0) + peak * env
    return out


class Engine:
    """engine.pipeline.Engine(static, population, sensitivity). Pure and deterministic."""

    def __init__(self, static: StaticData, population: PopulationModel, sensitivity: str = "none", *, clip: bool = True):
        self.static = static
        self.population = population
        self.clip = clip
        self.params = ParamSet(static.parameters.values(), sensitivity)  # type: ignore[arg-type]
        self.baseline: dict[str, float] = {**static.baseline_metrics, **baseline_lever_numbers(static.baseline_levers)}
        self.modules: dict[str, ModuleType] = {
            n: importlib.import_module(f"{__package__}.modules.{n}") for n in (*PRE_DISTRIBUTION, *POST_DISTRIBUTION)
        }
        self._bounds = {k: (m.plausible_min, m.plausible_max) for k, m in static.metrics.items()}

    # ------------------------------------------------------------------ init
    def _signals(self, month: int, seed: int, levers: Mapping[str, LeverValue], metrics: dict[str, float]) -> PopulationSignals:
        return PopulationSignals(month=month, seed=seed, levers=dict(levers), metrics=metrics)

    def init_country(self, config: RunConfig) -> tuple[dict[str, float], dict[str, float], HouseholdFrame]:
        metrics = dict(self.static.baseline_metrics)
        latent: dict[str, float] = {}
        for name in (*PRE_DISTRIBUTION, *POST_DISTRIBUTION):
            init = getattr(self.modules[name], "init", None)
            if init is not None:
                latent.update(init(self.baseline, self.params))
        frame = self.population.generate(config.seed, config.households)
        # calibrate the micro-simulation to the baseline metrics with one dry month-0 step (additive offsets)
        _, stats = self.population.step(frame, self._signals(0, config.seed, self.static.baseline_levers, metrics), self.params)
        raw = self._dist_values(stats)
        for k in DIST_METRICS:
            latent[f"dist.off_{k}"] = (metrics[k] / raw[k]) if k == "median_income" else (metrics[k] - raw[k])
            latent[f"dist.sm_{k}"] = metrics[k]
        return metrics, latent, frame

    @staticmethod
    def _dist_values(stats) -> dict[str, float]:  # type: ignore[no-untyped-def]
        top = float(stats.top_decile_share)
        return {
            "gini": float(stats.gini), "poverty_rate": float(stats.poverty_rate),
            "median_income": float(stats.median_income), "top_decile_share": top * 100.0 if top <= 1.5 else top,
        }

    # ------------------------------------------------------------------ step
    def _ctx(self, month: int, seed: int, prev: dict[str, float], latent: dict[str, float],
             levers: dict[str, LeverValue], shocks: dict[str, float], gov: GovernanceSignals) -> ModuleContext:
        return ModuleContext(
            month=month, seed=seed, prev=prev, baseline=self.baseline, latent=latent, levers=levers, shocks=shocks,
            params=self.params, governance=gov,
        )

    def _run(self, name: str, cur: dict[str, float], lat: dict[str, float], month: int, seed: int,
             levers: dict[str, LeverValue], shocks: dict[str, float], gov: GovernanceSignals) -> None:
        res = self.modules[name].step(self._ctx(month, seed, cur, lat, levers, shocks, gov))
        cur.update(res.metrics)
        lat.update(res.latent)

    def step(
        self, metrics: dict[str, float], latent: dict[str, float], frame: HouseholdFrame,
        levers: dict[str, LeverValue], shocks: dict[str, float], month: int, seed: int,
        governance: GovernanceSignals,
    ) -> tuple[dict[str, float], dict[str, float], HouseholdFrame]:
        cur, lat = dict(metrics), dict(latent)
        cut_prev = fiscal.apply_service_cut(levers, lat)
        shocks = security.expand(shocks, cut_prev, metrics, self.baseline, self.params)
        for name in PRE_DISTRIBUTION:
            self._run(name, cur, lat, month, seed, levers if name == "fiscal" else cut_prev, shocks, governance)
        lev = fiscal.apply_service_cut(levers, lat)
        frame = self._distribution(cur, lat, frame, lev, month, seed, shocks)
        for name in POST_DISTRIBUTION:
            self._run(name, cur, lat, month, seed, lev, shocks, governance)
        self._guard(cur, metrics)
        return cur, lat, frame

    def _distribution(self, cur: dict[str, float], lat: dict[str, float], frame: HouseholdFrame,
                      lev: dict[str, LeverValue], month: int, seed: int,
                      shocks: dict[str, float] | None = None) -> HouseholdFrame:
        sig = dict(cur)
        if shocks and "ext_low_skill_wage" in shocks:  # connected mode only; absent otherwise
            sig["ext_low_skill_wage"] = shocks["ext_low_skill_wage"]
        frame, stats = self.population.step(frame, self._signals(month, seed, lev, sig), self.params)
        raw = self._dist_values(stats)
        a = 1.0 - math.exp(-1.0 / (12.0 * self.params["pipeline.dist_smooth_tau"]))
        for k in DIST_METRICS:
            v = raw[k] * lat[f"dist.off_{k}"] if k == "median_income" else raw[k] + lat[f"dist.off_{k}"]
            sm = lat[f"dist.sm_{k}"] + (v - lat[f"dist.sm_{k}"]) * a
            lat[f"dist.sm_{k}"] = sm
            cur[k] = sm
        return frame

    def _guard(self, cur: dict[str, float], last: dict[str, float]) -> None:
        """Non-finite values are a bug and stop the run. With clip on, values are held inside plausible bounds."""
        for k, v in cur.items():
            if not math.isfinite(v):
                raise FloatingPointError(f"engine produced a non-finite {k} (last month: {last.get(k)})")
            if self.clip and k in self._bounds:
                lo, hi = self._bounds[k]
                v = min(max(v, lo), hi)
            cur[k] = v

    # ------------------------------------------------------------------ counterfactual
    def counterfactual(
        self, config: RunConfig, laws: list[Law], schedule: list[Shock], governance: list[GovernanceSignals],
        through_month: int, exclude_law_id: str | None = None,
    ) -> dict[str, list[float]]:
        """Replay months 1..through_month with effective levers = baseline + laws (minus `exclude_law_id`)."""
        metrics, latent, frame = self.init_country(config)
        kept = [law for law in laws if law.id != exclude_law_id]
        base = self.static.baseline_levers
        series = {k: [v] for k, v in metrics.items()}
        for m in range(1, through_month + 1):
            gov = governance[m - 1] if m - 1 < len(governance) else GovernanceSignals()
            metrics, latent, frame = self.step(
                metrics, latent, frame, effective_levers(base, kept, m), shock_intensity(schedule, m), m, config.seed, gov
            )
            for k, v in metrics.items():
                series.setdefault(k, []).append(v)
        return series


    def counterfactual_world(
        self, config: RunConfig, laws: dict[CountryId, list[Law]], schedule: list[Shock],
        governance: dict[CountryId, list[GovernanceSignals]], through_month: int,
        exclude: tuple[CountryId, str] | None = None,
    ) -> dict[CountryId, dict[str, list[float]]]:
        """Connected mode: replay all three countries jointly (with the external model) through `through_month`, with
        one law (country, law id) removed. Exact against the live run when nothing is excluded."""
        from .external import ExternalModel, merge_channels

        ext = ExternalModel(self.static, self.params)
        state = ext.init(config)
        base = self.static.baseline_levers
        kept = {c: [x for x in laws.get(c, []) if exclude is None or (c, x.id) != exclude] for c in COUNTRIES}
        init = {c: self.init_country(config) for c in COUNTRIES}
        metrics = {c: init[c][0] for c in COUNTRIES}
        latent = {c: init[c][1] for c in COUNTRIES}
        frames = {c: init[c][2] for c in COUNTRIES}
        series: dict[CountryId, dict[str, list[float]]] = {c: {k: [v] for k, v in metrics[c].items()} for c in COUNTRIES}
        for m in range(1, through_month + 1):
            levers = {c: effective_levers(base, kept[c], m) for c in COUNTRIES}
            shocks = shock_intensity(schedule, m)
            econ: dict[CountryId, CountryEconomy] = {c: CountryEconomy(metrics[c], latent[c], levers[c]) for c in COUNTRIES}
            state, channels, ext_metrics = ext.step(state, econ, schedule, m, config.seed)
            for c in COUNTRIES:
                gov_c = governance.get(c, [])
                gov = gov_c[m - 1] if m - 1 < len(gov_c) else GovernanceSignals()
                metrics[c], latent[c], frames[c] = self.step(
                    {**metrics[c], **ext_metrics[c]}, latent[c], frames[c], levers[c],
                    merge_channels(shocks, channels[c]), m, config.seed, gov,
                )
                for k, v in metrics[c].items():
                    series[c].setdefault(k, []).append(v)
        return series


__all__ = ["Engine", "shock_intensity", "adjust"]

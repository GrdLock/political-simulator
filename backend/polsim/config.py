"""Loads every YAML in config/ and data/ into validated contracts. Use `load_static()`; never parse YAML elsewhere."""

import os
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

from .contracts.common import LeverValue, WorldMode
from .contracts.metrics import Faction, MetricDef, ScorePreset
from .contracts.policy import Parameter, PolicyCatalogEntry, PolicyLever

ROOT = Path(os.environ.get("POLSIM_ROOT", Path(__file__).resolve().parents[2]))
CONFIG, DATA = ROOT / "config", ROOT / "data"
RUNS = Path(os.environ.get("POLSIM_RUNS", ROOT / "runs"))
load_dotenv(ROOT / ".env")


def read_yaml(path: Path) -> Any:
    with open(path, encoding="utf-8") as f:
        return yaml.load(f, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))


@dataclass(frozen=True)
class StaticData:
    levers: dict[str, PolicyLever]
    metrics: dict[str, MetricDef]
    factions: dict[str, Faction]
    presets: dict[str, ScorePreset]
    catalog: dict[str, PolicyCatalogEntry]
    parameters: dict[str, Parameter]
    baseline: dict[str, Any]
    """config/baseline.yaml"""
    sim: dict[str, Any]
    """config/sim.yaml"""
    models: dict[str, Any]
    """config/models.yaml"""
    shock_channels: dict[str, str]
    constitution: str

    @property
    def baseline_levers(self) -> dict[str, LeverValue]:
        return {k: v.baseline_value for k, v in self.levers.items()}

    @property
    def baseline_metrics(self) -> dict[str, float]:
        return {k: float(v) for k, v in self.baseline["metrics"].items()}

    def for_mode(self, mode: WorldMode) -> "StaticData":
        """The data a run may see. In isolated mode the connected-only levers, metrics and bills do not exist at all,
        so nothing downstream needs to check the mode."""
        if mode == "connected":
            return self
        levers = {k: v for k, v in self.levers.items() if not v.connected_only}
        metrics = {k: v for k, v in self.metrics.items() if not v.connected_only}
        return replace(
            self, levers=levers, metrics=metrics,
            catalog={k: e for k, e in self.catalog.items() if all(c.lever_id in levers for c in e.lever_changes)},
            baseline={**self.baseline, "metrics": {k: v for k, v in self.baseline["metrics"].items() if k in metrics}},
            shock_channels={k: v for k, v in self.shock_channels.items() if not k.startswith("ext_")},
        )


def _unique(items: list[Any], what: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for it in items:
        if it.id in out:
            raise ValueError(f"duplicate {what} id: {it.id}")
        out[it.id] = it
    return out


def load_parameters() -> dict[str, Parameter]:
    """data/parameters/<module>.yaml maps name -> {value, low, high, unit, source, notes}; id = '<module>.<name>'."""
    out: list[Parameter] = []
    for f in sorted((DATA / "parameters").glob("*.yaml")):
        out += [Parameter(id=f"{f.stem}.{k}", **v) for k, v in (read_yaml(f) or {}).items()]
    return _unique(out, "parameter")


def load_catalog() -> dict[str, PolicyCatalogEntry]:
    out: list[PolicyCatalogEntry] = []
    for f in sorted((DATA / "policy_catalog").glob("*.yaml")):
        out += [PolicyCatalogEntry(**e) for e in (read_yaml(f) or [])]
    return _unique(out, "catalog")


@lru_cache(maxsize=1)
def load_static() -> StaticData:
    return StaticData(
        levers=_unique([PolicyLever(**x) for x in read_yaml(DATA / "levers.yaml")], "lever"),
        metrics=_unique([MetricDef(**x) for x in read_yaml(DATA / "metrics.yaml")], "metric"),
        factions=_unique([Faction(**x) for x in read_yaml(DATA / "factions.yaml")], "faction"),
        presets=_unique([ScorePreset(**x) for x in read_yaml(CONFIG / "scoring.yaml")["presets"]], "preset"),
        catalog=load_catalog(),
        parameters=load_parameters(),
        baseline=read_yaml(CONFIG / "baseline.yaml"),
        sim=read_yaml(CONFIG / "sim.yaml"),
        models=read_yaml(CONFIG / "models.yaml"),
        shock_channels=read_yaml(DATA / "shock_channels.yaml"),
        constitution=(DATA / "constitution.md").read_text(encoding="utf-8"),
    )

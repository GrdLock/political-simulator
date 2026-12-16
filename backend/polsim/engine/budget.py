"""Static-plus-behavioural budget scoring for the Bill Compiler (no macro feedback, no interest effects)."""

from collections.abc import Mapping

from ..common.params import ParamSet
from ..config import StaticData
from ..contracts.common import LeverValue
from .modules.fiscal import FiscalState, baseline_floats, calibration, compute_budget, lever_floats
from .util import baseline_lever_numbers


def estimate_budget_impact(
    static: StaticData, levers_before: Mapping[str, LeverValue], levers_after: Mapping[str, LeverValue],
    metrics: Mapping[str, float],
) -> float:
    """Change in the deficit (% of GDP, positive = larger deficit) from moving `levers_before` to `levers_after`,
    evaluated at the current economic state `metrics`. Includes behavioural responses of tax bases (elasticities of
    taxable income, profit shifting, realizations, avoidance) and dollar programs scaled by current GDP per capita;
    excludes second-round macro effects, interest on the change, and the balanced-budget rule."""
    p = ParamSet(static.parameters.values())
    baseline = {**static.baseline_metrics, **baseline_lever_numbers(static.baseline_levers)}
    calib = calibration(baseline, p)
    base = baseline_floats(baseline)
    cur = {**static.baseline_metrics, **metrics}
    st = FiscalState(
        gdp_pc=cur["gdp_per_capita"], gap=cur["output_gap"], unemp=cur["unemployment"],
        part=cur["participation"], emissions_pc=cur["emissions"],
    )
    a = compute_budget(lever_floats(levers_before), base, st, p, calib)
    b = compute_budget(lever_floats(levers_after), base, st, p, calib)
    return (b.programs + b.ui - b.revenue) - (a.programs + a.ui - a.revenue)

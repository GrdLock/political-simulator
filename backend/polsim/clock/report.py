"""Self-contained HTML comparison report (inline SVG, no external assets)."""

import math
from html import escape
from typing import Any

from jinja2 import Environment

from ..config import StaticData
from ..contracts.common import COUNTRIES

TEMPLATE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>PolSim comparison report</title>
<style>
body{font:14px/1.5 system-ui,Segoe UI,sans-serif;margin:2rem auto;max-width:980px;padding:0 1rem;color:#1c2330}
h1{font-size:1.5rem}h2{font-size:1.15rem;margin-top:2.2rem;border-bottom:1px solid #d9dde4;padding-bottom:.3rem}
table{border-collapse:collapse;margin:.6rem 0}th,td{padding:.3rem .8rem;border-bottom:1px solid #e6e9ee;text-align:right}
th:first-child,td:first-child{text-align:left}th{font-weight:600;background:#f5f6f8}
.best{font-weight:700}.note{color:#5b6472;font-size:.9rem}svg{max-width:100%;height:auto}
.legend span{display:inline-block;margin-right:1.2rem}.sw{display:inline-block;width:.8rem;height:.8rem;margin-right:.3rem}
</style></head><body>
<h1>PolSim comparison report</h1>
<p class="note">{{ n_ok }} completed run(s) of {{ n_total }}. Years: {{ years }}. Scores are normalised so the shared
starting point is 100. All countries share the same seed, shocks, baseline and population in every run.</p>
<div class="legend">{% for c in countries %}<span><i class="sw" style="background:{{ c.color }}"></i>{{ c.name }}</span>{% endfor %}</div>
{% if failures %}<p class="note">Failed seeds: {% for f in failures %}{{ f.seed }} ({{ f.error }}){% if not loop.last %}; {% endif %}{% endfor %}</p>{% endif %}
<h2>Overall score distribution (Balanced weights)</h2>{{ dist_svg|safe }}
<table><tr><th>Country</th><th>Mean</th><th>Std</th><th>Min</th><th>Median</th><th>Max</th></tr>
{% for r in dist_rows %}<tr><td>{{ r.name }}</td><td>{{ r.mean }}</td><td>{{ r.std }}</td><td>{{ r.min }}</td><td>{{ r.median }}</td><td>{{ r.max }}</td></tr>{% endfor %}</table>
<h2>Mean trajectory (Balanced overall; band = one standard deviation)</h2>{{ traj_svg|safe }}
<h2>Category scores (mean across seeds)</h2>
<table><tr><th>Category</th>{% for c in countries %}<th>{{ c.name }}</th>{% endfor %}</tr>
{% for row in cat_rows %}<tr><td>{{ row.name }}</td>{% for v in row.cells %}<td{% if v.best %} class="best"{% endif %}>{{ v.text }}</td>{% endfor %}</tr>{% endfor %}</table>
<h2>All weightings</h2>
<table><tr><th>Preset</th>{% for c in countries %}<th>{{ c.name }} mean</th>{% endfor %}{% for c in countries %}<th>{{ c.name }} win share</th>{% endfor %}</tr>
{% for row in preset_rows %}<tr><td>{{ row.name }}</td>{% for v in row.means %}<td{% if v.best %} class="best"{% endif %}>{{ v.text }}</td>{% endfor %}{% for v in row.wins %}<td>{{ v }}</td>{% endfor %}</tr>{% endfor %}</table>
<p class="note">Win share is the fraction of seeds in which the country had the highest overall score under that
weighting; ties split equally.</p>
</body></html>"""


def _mean(x: list[float]) -> float:
    return sum(x) / len(x) if x else float("nan")


def _std(x: list[float]) -> float:
    if len(x) < 2:
        return 0.0
    m = _mean(x)
    return math.sqrt(sum((v - m) ** 2 for v in x) / (len(x) - 1))


def _quant(x: list[float], q: float) -> float:
    s = sorted(x)
    if not s:
        return float("nan")
    pos = (len(s) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def _f(v: float, d: int = 1) -> str:
    return "n/a" if v != v else f"{v:.{d}f}"


def _nice_range(lo: float, hi: float) -> tuple[float, float]:
    if hi - lo < 1e-9:
        lo, hi = lo - 1, hi + 1
    pad = (hi - lo) * 0.08
    return lo - pad, hi + pad


def distribution_svg(values: dict[str, list[float]], colors: dict[str, str], names: dict[str, str]) -> str:
    w, h, left, right, row_h = 900, 0, 120, 30, 60
    allv = [v for xs in values.values() for v in xs]
    if not allv:
        return "<p class='note'>No data.</p>"
    lo, hi = _nice_range(min(allv), max(allv))
    h = row_h * len(values) + 50

    def x(v: float) -> float:
        return left + (v - lo) / (hi - lo) * (w - left - right)

    out = [f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="Score distribution per country">']
    for i in range(6):
        t = lo + (hi - lo) * i / 5
        out.append(f'<line x1="{x(t):.1f}" x2="{x(t):.1f}" y1="10" y2="{h - 30}" stroke="#e6e9ee"/>')
        out.append(f'<text x="{x(t):.1f}" y="{h - 12}" font-size="11" text-anchor="middle" fill="#5b6472">{t:.1f}</text>')
    if lo < 100 < hi:
        out.append(f'<line x1="{x(100):.1f}" x2="{x(100):.1f}" y1="10" y2="{h - 30}" stroke="#8a93a2" stroke-dasharray="4 3"/>')
    for i, (c, xs) in enumerate(values.items()):
        y = 20 + i * row_h + row_h / 2 - 10
        col = colors[c]
        out.append(f'<text x="{left - 10}" y="{y + 4:.1f}" font-size="12" text-anchor="end">{escape(names[c])}</text>')
        if not xs:
            continue
        q1, med, q3 = _quant(xs, 0.25), _quant(xs, 0.5), _quant(xs, 0.75)
        out.append(f'<line x1="{x(min(xs)):.1f}" x2="{x(max(xs)):.1f}" y1="{y:.1f}" y2="{y:.1f}" stroke="{col}"/>')
        out.append(
            f'<rect x="{x(q1):.1f}" y="{y - 11:.1f}" width="{max(1.0, x(q3) - x(q1)):.1f}" height="22" fill="{col}" fill-opacity="0.25" stroke="{col}"/>'
        )
        out.append(f'<line x1="{x(med):.1f}" x2="{x(med):.1f}" y1="{y - 11:.1f}" y2="{y + 11:.1f}" stroke="{col}" stroke-width="3"/>')
        for j, v in enumerate(xs):
            jitter = ((j * 37) % 11 - 5) * 1.6
            out.append(f'<circle cx="{x(v):.1f}" cy="{y + jitter:.1f}" r="2.6" fill="{col}" fill-opacity="0.8"/>')
    out.append("</svg>")
    return "".join(out)


def trajectory_svg(
    series: dict[str, list[tuple[int, float, float]]], colors: dict[str, str], names: dict[str, str]
) -> str:
    """series: country -> [(month, mean, std)]."""
    pts = [p for s in series.values() for p in s]
    if not pts:
        return "<p class='note'>No data.</p>"
    w, h, left, right, top, bottom = 900, 360, 55, 20, 15, 35
    xmax = max(p[0] for p in pts) or 1
    lo, hi = _nice_range(min(p[1] - p[2] for p in pts), max(p[1] + p[2] for p in pts))

    def x(m: float) -> float:
        return left + m / xmax * (w - left - right)

    def y(v: float) -> float:
        return top + (hi - v) / (hi - lo) * (h - top - bottom)

    out = [f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="Mean overall score over time">']
    for i in range(6):
        t = lo + (hi - lo) * i / 5
        out.append(f'<line x1="{left}" x2="{w - right}" y1="{y(t):.1f}" y2="{y(t):.1f}" stroke="#e6e9ee"/>')
        out.append(f'<text x="{left - 6}" y="{y(t) + 4:.1f}" font-size="11" text-anchor="end" fill="#5b6472">{t:.1f}</text>')
    for yr in range(0, xmax // 12 + 1, max(1, (xmax // 12) // 10)):
        out.append(f'<text x="{x(yr * 12):.1f}" y="{h - 12}" font-size="11" text-anchor="middle" fill="#5b6472">Y{yr}</text>')
    for c, s in series.items():
        if not s:
            continue
        col = colors[c]
        upper = " ".join(f"{x(m):.1f},{y(mu + sd):.1f}" for m, mu, sd in s)
        lower = " ".join(f"{x(m):.1f},{y(mu - sd):.1f}" for m, mu, sd in reversed(s))
        out.append(f'<polygon points="{upper} {lower}" fill="{col}" fill-opacity="0.15"/>')
        line = " ".join(f"{x(m):.1f},{y(mu):.1f}" for m, mu, _ in s)
        out.append(f'<polyline points="{line}" fill="none" stroke="{col}" stroke-width="2"><title>{escape(names[c])}</title></polyline>')
    out.append("</svg>")
    return "".join(out)


def render_report(results: list[dict[str, Any]], static: StaticData) -> str:
    ok = [r for r in results if r["state"] == "finished" and r["countries"]]
    info = static.sim["countries"]
    colors = {c: info[c]["color"] for c in COUNTRIES}
    names = {c: info[c]["name"] for c in COUNTRIES}
    balanced = {c: [r["countries"][c]["overall"]["balanced"] for r in ok] for c in COUNTRIES}
    dist_rows = [
        {
            "name": names[c], "mean": _f(_mean(v)), "std": _f(_std(v)), "min": _f(min(v)) if v else "n/a",
            "median": _f(_quant(v, 0.5)), "max": _f(max(v)) if v else "n/a",
        }
        for c, v in balanced.items()
    ]
    traj: dict[str, list[tuple[int, float, float]]] = {}
    for c in COUNTRIES:
        by_month: dict[int, list[float]] = {}
        for r in ok:
            for month, val in r["countries"][c]["trajectory"]:
                by_month.setdefault(month, []).append(val)
        traj[c] = [(m, _mean(v), _std(v)) for m, v in sorted(by_month.items())]
    cats = [k for k in static.sim.get("categories", [])]
    cat_rows = []
    for cat in cats:
        means = {c: _mean([r["countries"][c]["categories"].get(cat, float("nan")) for r in ok]) for c in COUNTRIES}
        best = max((v for v in means.values() if v == v), default=None)
        cat_rows.append(
            {"name": cat.replace("_", " ").title(),
             "cells": [{"text": _f(means[c]), "best": best is not None and means[c] == best} for c in COUNTRIES]}
        )
    preset_rows = []
    for pid, preset in static.presets.items():
        vals = {c: [r["countries"][c]["overall"][pid] for r in ok] for c in COUNTRIES}
        means = {c: _mean(v) for c, v in vals.items()}
        wins: dict[str, float] = dict.fromkeys(COUNTRIES, 0.0)
        for i in range(len(ok)):
            top = max(vals[c][i] for c in COUNTRIES)
            winners = [c for c in COUNTRIES if vals[c][i] == top]
            for c in winners:
                wins[c] += 1 / len(winners)
        best = max((v for v in means.values() if v == v), default=None)
        preset_rows.append(
            {"name": preset.name,
             "means": [{"text": _f(means[c]), "best": best is not None and means[c] == best} for c in COUNTRIES],
             "wins": [f"{100 * wins[c] / len(ok):.0f}%" if ok else "n/a" for c in COUNTRIES]}
        )
    years = max((r["countries"]["R"]["trajectory"][-1][0] for r in ok), default=0) // 12
    env = Environment(autoescape=True)
    return env.from_string(TEMPLATE).render(
        n_ok=len(ok), n_total=len(results), years=years,
        countries=[{"name": names[c], "color": colors[c]} for c in COUNTRIES],
        failures=[r for r in results if r not in ok], dist_svg=distribution_svg(balanced, colors, names),
        dist_rows=dist_rows, traj_svg=trajectory_svg(traj, colors, names), cat_rows=cat_rows,
        preset_rows=preset_rows,
    )

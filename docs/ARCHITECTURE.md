# Architecture

A Python backend runs the simulation and stores it in SQLite. A React app shows it live over a WebSocket. Everything runs
on your own computer.

```
AI agents ──> bills ──> laws ──> policy settings ("levers") ──> outcome engine ──> metrics ──> scores
(propose, argue,        (text compiled to                       (formulas only,
 vote, veto, rule)       setting changes)                        never told the country)
```

## Folders

| Folder | Contents |
|---|---|
| `backend/polsim/contracts/` | Shared data shapes and interfaces. Start with `interfaces.py`. |
| `backend/polsim/engine/` | The outcome engine, one module per topic |
| `backend/polsim/population/` | Households, citizen personas, party membership |
| `backend/polsim/agents/` | Access to AI models, retries, fallbacks, citizens |
| `backend/polsim/legislature/`, `executive/`, `judiciary/`, `elections/`, `shocks/` | Political institutions and events |
| `backend/polsim/governance/` | The monthly order of politics in one country |
| `backend/polsim/clock/`, `state/`, `api/` | Running, saving and serving a simulation |
| `frontend/` | The dashboard. See [its README](../frontend/README.md). |
| `data/` | Levers, metrics, factions, policy catalog, model parameters, the shared constitution |
| `config/` | Starting conditions, calendar and rules, score weights, AI models |

## One simulated month

1. Shocks for the month start or end. They are the same in every country.
2. Each country runs its politics: court, Congress, president, citizens, elections.
3. Laws in force are turned into policy settings.
4. The engine computes the month for each country.
5. Party membership, life events and scores update, and the month is saved as one transaction.

A run can therefore stop at any month and resume with the same result.

## Politics, in order

January: winners take office and, every second year, Congress elects leaders and forms committees. Every month: court
vacancies and cases, the bill pipeline (draft, committee, floor, other chamber, president), executive orders, citizen
discussions and polls. November: elections.

A floor vote first gets a formula-based estimate for each member. Only members near 50/50 are sent to the AI, in one
batch, so AI time goes where the outcome is open.

## The engine

Each file in `backend/polsim/engine/modules/` owns a set of metrics and exposes:

```python
def init(baseline, params) -> dict[str, float]   # hidden stocks at month 0
def step(ctx) -> ModuleResult                    # one month
```

Order each month: education, macro, labor, prices, fiscal, household incomes, health, crime, environment, freedom, trust,
wellbeing. Values move part of the way to a target each month.

Rules every module follows:
1. With no laws and no shocks, every metric stays near its start, apart from normal economic growth.
2. Effects are smooth, have diminishing returns and carry costs at the extremes.
3. Where research disagrees, the parameter uses a middle value and the disagreement goes into its low and high values.
   Policies favored by any party get the same scrutiny.
4. Random noise is small and identical across countries.

Parameters live in `data/parameters/<module>.yaml` with a value, a range, a unit and a source note. See
[METHODOLOGY.md](METHODOLOGY.md) for how far those sources can be trusted.

## Exported runs

`pnpm build:export` builds the dashboard as one HTML file with its scripts, styles and fonts inside. The backend
(`api/export.py`) adds the run's data as compressed blocks and rebuilds the page whenever the dashboard's source changes. In
the exported page, `frontend/src/snapshot/api.ts` answers the same calls the server would, so every view works unchanged.

## Randomness

All randomness comes from named streams derived from the run's seed. Streams for shared events never include the country,
so every country faces the same luck.

## Changing the data shapes

Edit `backend/polsim/contracts/`, then regenerate the TypeScript types:

```powershell
cd backend; uv run python ../scripts/export_ts.py
```

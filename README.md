# PolSim: a political simulator

Three countries start out identical. One is governed by Republicans, one by Democrats and one by Libertarians. For 20
simulated years, AI agents write bills, argue, vote, veto, rule in court and stand for election, and a formula-based model
works out what happens to income, health, crime, debt, freedom and more, about 40 measures in all. You watch it on a live dashboard.

It runs on your own computer with a free local AI model. No account or API key is needed.

> **A thought experiment, not a forecast.** It shows what one set of assumptions implies, not which party is right. The
> model's numbers have not been checked against their cited sources. Read [what not to conclude](#what-not-to-conclude)
> before quoting a result.

![Overview of a finished 20-year run](docs/images/overview.webp)

| | |
|---|---|
| ![Bills by stage](docs/images/capitol.webp) | ![List of laws](docs/images/laws.webp) |
| **Capitol**: every bill from draft to law | **Laws**: what each law changed and its estimated effect |
| ![Nine justices and the docket](docs/images/court.webp) | ![Metric comparison](docs/images/compare.webp) |
| **Supreme Court**: cases, rulings and precedents | **Compare**: any measure, side by side |

*Screenshots show a single test run in which formulas stood in for the AI. They are not a result.*

## How it works

1. **Same start.** All three countries have the same households, jobs, laws and districts. The same recessions,
   pandemics and disasters hit each one in the same month.
2. **AI agents decide.** Members of Congress, presidents, justices and citizens each have a personality and a place
   within their party. All three countries use the same instructions.
3. **Laws become settings.** A bill's text is turned into changes on a fixed list of policy settings, such as a tax rate
   or a spending level.
4. **Formulas calculate.** Only those settings reach the outcome model. The AI never sets a result, and the model is never
   told which country or party it is calculating for.
5. **Scores compare.** Each measure is compared with its starting value, where 100 means no change. You choose how much
   each area counts.

More detail: [methodology](docs/METHODOLOGY.md), [architecture](docs/ARCHITECTURE.md),
[design decisions](docs/DESIGN_DECISIONS.md), [API](docs/API.md).

## Install

You need:

- [uv](https://docs.astral.sh/uv/getting-started/installation/), which installs the right Python version for you
- [Node.js](https://nodejs.org/) 22 or newer and [pnpm](https://pnpm.io/installation)
- [Ollama](https://ollama.com/download), running. The default model, `qwen3.5:9b`, is a download of several gigabytes and
  needs about 6 GB of free graphics memory.

PolSim is developed and tested on Windows 11.

### Windows (PowerShell 7)

```powershell
git clone https://github.com/GrdLock/political-simulator.git
cd political-simulator
scripts/setup.ps1
```

Setup installs the dependencies and downloads the AI model. To start PolSim:

```powershell
scripts/dev.ps1
```

Your browser opens http://localhost:5173. Press **Ctrl+C** in the terminal to stop.

### macOS and Linux

Not tested yet, but the parts are cross-platform. Install once:

```bash
git clone https://github.com/GrdLock/political-simulator.git
cd political-simulator
(cd backend && uv sync)
(cd frontend && pnpm install)
ollama pull qwen3.5:9b
```

Then run these in two terminals and open http://localhost:5173:

```bash
cd backend && uv run uvicorn polsim.api.app:app --port 8000
```

```bash
cd frontend && pnpm dev
```

## Your first run

Select **Start run** and choose:

| Choice | What it does |
|---|---|
| **Isolated** world (default) | No contact between countries. Everyone belongs to their country's party, with a range of views inside it. |
| **Connected** world | Adds trade, migration and an outside world. People can change party, and other parties can win seats. |
| **Open Mode** (Isolated only) | Other parties exist and can win elections. |
| **Security events** | Adds war with an outside power, terrorist attacks, cyberattacks and civil unrest. On by default. |
| **AI profile** | `local` uses Ollama and is the default. `mock` uses formulas instead of AI and finishes in about a minute, which is a good first try. Two further profiles use paid hosted models. |
| **Minutes per year** | The pace you would like. The clock waits for the AI, so a local run can be much slower. |

A simulated year took about 23 minutes with the default model on a 10 GB graphics card, so expect around eight hours for 20 years. You can pause at any time, close PolSim and load the run again later.

To keep the AI from using the whole graphics card, put `POLSIM_GPU_LIMIT=60` in `.env` and restart PolSim. The AI then rests between answers so the card is busy about 60% of the time, and runs take correspondingly longer. It still needs the same graphics memory.

To look around without a backend or AI, run `pnpm dev` in `frontend` and open http://localhost:5173/?mock=1.

## Share a run

Select **Export** next to **Save** to turn the current run into one HTML file. Anyone can open it in a current browser,
without installing PolSim or being online. It has the same pages, charts, menus and data, including Replay and the effect of every law. Only the
buttons that would start or change a run are switched off. A run has to be paused or finished before you export it.

A 20-year run makes a file of about 20 MB and takes a few minutes, because the effect of every law is calculated in advance.
The same from the command line, with the run's folder name from `runs/`:

```powershell
cd backend; uv run polsim export <run-id>
```

## Many runs at once

One run is one story. To compare fairly, repeat with different random seeds:

```powershell
scripts/headless.ps1 -Years 20 -Seeds 20
```

This uses formulas instead of AI and writes `report.html` and `comparison.csv` under `runs/`. Add `-World connected` for
the connected world, `-NoSecurityEvents` to leave out war, terrorism, cyberattacks and unrest, or `-Sensitivity low` or `-Sensitivity high` to test weaker or stronger assumptions.

## Change the settings

| File | Contents |
|---|---|
| `config/models.yaml` | Which AI model answers what. Change `local` to use another Ollama model. |
| `config/scoring.yaml` | How much each area counts in the score |
| `config/baseline.yaml` | Starting conditions |
| `config/sim.yaml` | Election calendar and political rules |
| `data/` | Policies, measures, party factions and every number in the model |

The paid API profile needs a key: copy `.env.example` to `.env` and put it there. Git ignores that file.

## What not to conclude

- **Most sources are unchecked.** Many numbers name a study, but an AI wrote them from memory and nobody has compared them
  with the originals. The same goes for how strongly each party supports each policy.
- **"Better" is a value judgment.** People disagree about what should count and how much. Change the weights and the ranking
  can change.
- **AI models have political leanings** that identical instructions reduce but do not remove.
- **The model is a large simplification** of how economies and politics work.

Corrections to sources and parameters are the most useful contribution. Each one is a line in `data/parameters/`.

## Tests

```powershell
cd backend; uv run pytest -q; uv run ruff check .; uv run pyright
```

```powershell
cd frontend; pnpm test; pnpm lint; pnpm build
```

## Status

Early and under active development. Full 20-year runs work with formulas standing in for the AI. Long runs with a local AI
model are still being tested. In the Connected world, other parties win seats in Congress, but the governing party has won
every presidential election in tests so far.

## License

[MIT](LICENSE)

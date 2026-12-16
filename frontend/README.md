# PolSim frontend

React 19, Vite, TypeScript, Tailwind v4 (CSS-first tokens in `src/index.css`), framer-motion, ECharts (tree-shaken), zustand.

Commands: `pnpm dev`, `pnpm build`, `pnpm lint`, `pnpm test`, `pnpm fixtures` (rebuild `src/mock/fixtures/*.json` from `data/` and `config/`).

## Demo mode

Open `/?mock=1` (or set `VITE_MOCK=1`; `?mock=0` turns it off). A deterministic generator (`src/mock/generator.ts`) writes a full 20-year run as real `SimEvent`s for every event type and plays it back live. A "Demo data" badge is always shown. `world=connected` makes the demo run use the connected world (trade, migration, outside world; see the World view). Extra params: `month=N` pre-plays N months, `paused=1`, `profile=local|plan|api|mock`. A hold occurs at month 150 under `plan` to exercise the holding banner. Demo pace is 30x the dial.

## How to build a view

Replace `src/views/<Name>/index.tsx` (default export a component). Routes and nav come from `src/views/registry.tsx`. Views render inside the shell after meta and the first state snapshot have loaded, so `useMeta()` is never null.

### Data (zustand `useSim` in `src/stores/sim.ts`)
- `useSim(s => s.world)` is a `WorldState`; entities live in `world.countries[R|D|L]` (bills, votes, laws, justices, cases, precedents, citizens, posts, polls, elections, politicians, institutions, scores).
- `useSim(s => s.series)` is `{months, series[country][metric][]}` (index i is months[i], month 0 is baseline). Also `status` (`RunStatus`), `feed.headlines`, `feed.warnings`, `meta`, `connection`.
- `applyEvents(world, series, events)` in `src/stores/reducer.ts` is pure and shared by live, snapshot catch-up and replay. For Replay, fold `api.runEvents()` pages through it into local state. Events are batched to one render per frame by `pushEvents`.
- `src/api` exports `api` (REST client, or the demo backend in mock mode). `src/ws/client.ts` has `resync()`; call it after start/load.

### Hooks (`src/hooks`)
`useMeta`, `useMetricMap`, `useWeights`, `useScores` (per-country overall and category series computed from metrics with current weights), `useCountries`, `useCountryState(id)`, `useCurrentMonth`, `useStartYear`.

### Scoring and formatting (`src/lib`)
`score.ts` (normalizeMetric, categoryScores, overallScore, scoreSeries, rankCountries), `format.ts` (`formatMetric`, `formatMetricDelta`, `formatScore`, `formatUsd`), `time.ts` (`monthLabel`, `calendarOf`), `laws.ts` (`lawRelatesToMetric`, `rankLaws`), `countries.ts` (`COUNTRY_IDS` = R, D, L; `countryInk(c)` for text, `countryMark(c)` for fills).

### Components (`src/components`, import from the barrel)
Card, Stat, Badge, CountryTag, CountryGlyph, FactionTag, Button, Tabs, SegmentedControl, Drawer, Dialog, Popover, Tooltip, Slider, Select, Toggle, Skeleton, EmptyState, ErrorState, PageHeader, ViewPlaceholder, WeightsEditor, WeightsPopover, PresetPicker, EChart (+ `useChartTokens`, `baseOption`), LineChart (markers, bands, baseline), Radar, Sparkline. To use more chart types, register them in `components/echarts.ts`.

Theme and weights live in `usePrefs` (persisted as `polsim.prefs`). Country identity uses color plus a shape: circle R, square D, diamond L. Colors: use CSS vars `var(--c-R)` for marks and `var(--c-R-ink)` for text; avoid Tailwind classes named like `border-r` colors (use `ctry-r` tokens).

Demo assumptions: approval, poll and citizen approval values are percentages (0 to 100); sentiment is -1 to 1; shares and turnout are 0 to 1; `budget_impact_estimate` is percent of GDP per year.

# Design decisions

Choices that shape the results, and why they were made.

| ID | Decision | Why |
|---|---|---|
| D-001 | All AI roles run on a local Ollama model by default. Hosted models are opt-in. | No account, key or cost is needed to use the simulator. |
| D-002 | Lever changes use the field names `from_value` and `to_value`. | `from` is a reserved word in Python. |
| D-003 | The engine steps monthly, using annual rates and partial adjustment. | Laws take effect mid-year; this gives the same yearly dynamics without jumps. |
| D-004 | Policy settings are a pure function of the starting settings, the laws and the month. | Striking down a law and asking "what if it had never passed?" both become "leave this law out". |
| D-005 | Scores use `100 + 100*tanh(sign*(value-start)/scale)`. | Ratios break for metrics that start near zero, such as growth. The start is exactly 100 and outliers level off smoothly. |
| D-006 | The approval and trust metrics come from the engine only. Citizen polls are shown separately. | AI output must never set a metric. Citizens still vote, which changes who governs. |
| D-007 | Every AI call has a formula-based fallback. The `mock` profile uses only those. | Unusable answers need a safe fallback, and it makes the whole political process testable without AI. |
| D-008 | Citizen votes and polls are batched, about 10 people per call. | Hundreds of separate calls a year would not fit one local graphics card. |
| D-009 | Abortion policy exists as a setting but does not enter the freedom scores. | Scoring it either way would build one side's values into the result. |
| D-010 | Each party's score preset moves exactly 0.20 of weight away from Balanced. | Keeps the presets structurally equal. |
| D-011 | Every country starts with 0.5% of GDP for infrastructure and 0.05% for public health. | Upkeep of what already exists. A literal zero makes the starting state unstable. |
| D-012 | The default local model is `qwen3.5:9b`. | Best balance of speed and accuracy of those tried on a 10 GB graphics card. `qwen3.5:4b` is a lighter alternative. |
| D-013 | If the AI needs longer than the chosen pace, the clock waits. | Quality comes before speed, and nothing is silently skipped. |
| D-014 | The starting deficit is 1.44% of GDP. | It is the level that holds debt steady at 40% of GDP, so no hidden correction is needed. |
| D-015 | Judicial methods such as originalism or living constitutionalism carry no built-in deference to lawmakers. | Those labels track party, so any value there would tilt courts by country. |
| D-016 | Citizen poll prompts include a suggested rating from a formula. | Without it the local model showed almost no partisan gap in approval. Polls never enter a metric or score. |
| D-017 | An optional *Connected* world adds trade, migration and an outside world. Isolated is the default. | Isolated gives the cleanest comparison. In Connected, countries affect each other, and the app says so. |
| D-018 | Isolated: every citizen belongs to their country's governing party, spread across its factions. Connected and Open Mode: every country starts with the same-sized home majority (50%, 17% each other party, 16% independent). | A country run by a party should be that party's country. Households, incomes, jobs and health are still identical everywhere, and party never enters the engine. |
| D-019 | Connected: voters and politicians can switch party, migrants bring their origin's party mix, and any party can win office. | One rule set applies to every party. |
| D-020 | Every law carries a seeded legal weakness that depends only on what the law does. | Otherwise courts appointed by the governing party upheld everything. The same law has the same risk in every country. |
| D-021 | The president's prompt says a veto is for a bill that works against their priorities as a whole, and includes a formula-based estimate of how well the bill fits. | The local model vetoed many of its own party's bills over small mismatches. The same wording and thresholds apply to every party. |

# Methodology

PolSim is a thought experiment, not a forecast. It shows what one set of published estimates and assumptions implies when
three governments make different choices. Read differences between countries as "under these assumptions", never as proof.

## What decides what

- **AI agents decide.** Members of Congress, presidents, justices and citizens draft, argue, vote, veto, rule and react.
- **A formula-based engine calculates.** Agents never set an outcome. A bill's text is turned into changes on a fixed list
  of policy settings ("levers"). Only those settings reach the engine, which computes every metric.
- The engine is never told which country or party it is calculating for.

## What is identical, and what is not

Identical in all three countries at the start: every household, income, job, health state, law, metric and district, and
the whole schedule of recessions, pandemics, disasters and other shocks.

Different by design:
- **Party membership.** In Isolated mode everyone belongs to their country's governing party, with views spread across its
  factions. In Connected mode and Open Mode each country starts with a home majority of the same size (50%, with 17% for
  each other party and 16% independents). Party affects elections, polls and votes in Congress, never an outcome directly.
- **The governing party and its factions.**

## World modes

- **Isolated** (default): closed economies. This is the cleanest comparison, because nothing one country does can affect
  another.
- **Connected**: the countries trade, people migrate, and there is an outside world. Voters and politicians can change
  party, and any party can win office. Results are **not** independent of each other: one country's tariffs, recessions
  and emigration change its neighbors' numbers.

## Scores

Each metric is compared with its starting value: `100 + 100 * tanh(direction * (value - start) / scale)`. 100 means no
change from the start, above 100 is better. A category is the average of its metrics, and the overall score is a weighted
average of categories. Things to know:
- Income and GDP normally grow over 20 years, so their scores rise even if policy does nothing. Health cost per person
  also grows and scores lower for the same reason. Compare countries with each other, not only with 100.
- "Better" is a value judgment. Some metrics, such as emissions or economic freedom, are ones the parties weigh very
  differently. The weights are yours to change, and each party preset moves the same total weight.

## Where the numbers come from

- The engine has about 660 parameters. Roughly a quarter are labelled *modeling assumption*.
- The rest name a study or dataset. **These citations, and the values taken from them, were written by an AI from memory.
  They have not been checked against the original papers.** Some may be misattributed or misquoted. Treat them as leads to
  check, not as verified evidence.
- The same applies to the party and faction support scores in the policy catalog. They are estimates informed by party
  platforms and polling, not measured values. They matter: they influence which bills pass.
- Each parameter has a low and a high value. Run a batch with `-Sensitivity low` or `-Sensitivity high` to see whether a
  conclusion survives.

## When governments lose

In Connected mode and Open Mode any party can win office. Voters judge the president's party on its record, whichever party that
is. Poor approval or a worsening economy costs it votes about three times as fast as a good record earns them, and some voters who want
a change move to the stronger challenger. In 24 test runs of 20 years without AI, home-party governments lost 15% of presidential
elections: 56% when approval was below 42%, and 2% when it was 48% or higher. Other parties always lost the next election, because
the home party starts with the most supporters. These figures can differ when AI citizens vote.

## Security events

War, terrorist attacks, cyberattacks and civil unrest are optional. Like every other shock, they come from the seed and reach
all three countries in the same month with the same severity. The damage then depends on each country, by one shared formula:

| Event | Average per 20 years | Less damage with | More damage with |
|---|---|---|---|
| War with an outside power | 0.5 | Defense spending | Low defense spending |
| Terrorist attack | 1.5 | Police spending | Low police spending |
| Cyberattack | 2 | Infrastructure and research spending | Low spending on both |
| Civil unrest | 1.5 | Low unemployment, poverty and inequality, high trust | The opposite |

Damage stays between 0.5 and 1.75 times the average. The sizes are modeling assumptions in `data/parameters/security.yaml`,
and politicians react to the results, not to the event itself.

## Known simplifications

- **Courts.** Every law has a hidden legal weakness that depends only on what the law does, so the same law carries the same
  risk everywhere. Without it, courts appointed by the governing party upheld everything. Justices differ from one
  another by ideology, but how much a whole bench agrees with its government is not counted.
- **Citizen polls are partly formula-guided.** Poll questions include a suggested rating computed from the person's
  circumstances and party, because the local AI model showed almost no partisan difference without it. Polls never change
  an outcome metric, though persona votes do count in elections.
- **Contested votes only.** The AI votes for members whose position is uncertain. Clear-cut votes follow a formula.
- **Local model quality.** The default is a small model running on this computer. When it gives unusable answers after
  retries, a formula-based fallback is used; the run records how often.
- **Party switching rates, turnout, term-limit and scandal effects** are assumptions.
- AI models have political leanings of their own. Identical prompts reduce this but cannot remove it.

## Checking it yourself

- The same seed with the `mock` profile (formulas instead of AI) gives the same run. Live AI runs vary in what agents say and decide.
- One run is one story. Use many seeds before drawing any conclusion.
- Law attribution reruns the history without one law. In Isolated mode this is exact. In Connected mode all three countries
  are rerun together.

// Builds src/mock/fixtures/*.json from the project's yaml files. Run: pnpm fixtures
import { readFileSync, readdirSync, writeFileSync, mkdirSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { parse } from 'yaml'

const here = dirname(fileURLToPath(import.meta.url))
const root = join(here, '..', '..')
const out = join(here, '..', 'src', 'mock', 'fixtures')
mkdirSync(out, { recursive: true })
const yml = (p) => parse(readFileSync(join(root, p), 'utf8'))

const scoring = yml('config/scoring.yaml')
const sim = yml('config/sim.yaml')
const baseline = yml('config/baseline.yaml')
const metrics = yml('data/metrics.yaml').map((m) => ({ decimals: 1, description: '', connected_only: false, ...m }))
const levers = yml('data/levers.yaml').map((l) => ({
  min: null, max: null, allowed_values: null, value_ideology: null, description: '', unit: '', ideology: {}, connected_only: false, ...l,
}))
const factions = yml('data/factions.yaml').map((f) => ({ ...f }))

const countries = Object.entries(sim.countries).map(([id, c]) => ({ id, name: c.name, party_name: c.party_name, color: c.color }))
const presets = scoring.presets.map((p) => ({ id: p.id, name: p.name, description: p.description, weights: p.weights }))

const meta = {
  countries,
  metrics,
  metric_baselines: baseline.metrics,
  levers,
  factions,
  presets,
  default_config: {
    seed: 42, years: 20, minutes_per_year: 7.5, open_mode: false, world_mode: 'isolated', governance: 'agents', llm_profile: 'local', sensitivity: 'none',
    house_size: 61, senate_size: 21, personas_per_country: 150, households: 10000, start_year: 2025, label: '',
  },
}
writeFileSync(join(out, 'meta.json'), JSON.stringify(meta))

const dir = join(root, 'data', 'policy_catalog')
const catalog = readdirSync(dir).filter((f) => f.endsWith('.yaml')).flatMap((f) => yml(`data/policy_catalog/${f}`))
writeFileSync(join(out, 'catalog.json'), JSON.stringify(catalog))

const constitution = readFileSync(join(root, 'data', 'constitution.md'), 'utf8')
writeFileSync(join(out, 'docs.json'), JSON.stringify({ constitution }))

console.log(`fixtures: ${metrics.length} metrics, ${levers.length} levers, ${factions.length} factions, ${catalog.length} catalog entries`)

import { useEffect, useMemo } from 'react'
import { useSim } from '../stores/sim'
import { usePrefs } from '../stores/prefs'
import { scoreAllCountries, type ScoresByCountry, type Weights } from '../lib/score'
import type { MetaPayload, MetricDef, CountryState } from '../types/contracts'
import { COUNTRY_IDS, type CountryId } from '../lib/countries'
import { visibleMeta } from '../lib/world'

/** Meta is guaranteed by the app shell before any view renders. */
export function useMeta(): MetaPayload {
  const meta = useSim((s) => s.meta)
  if (!meta) throw new Error('useMeta used before meta loaded')
  return meta
}

/** True when the active run uses the connected world (trade, migration and an outside world). */
export const useConnected = () => useSim((s) => (s.world?.run_config.world_mode ?? s.status?.world_mode) === 'connected')

/** Meta without connected-only metrics and levers unless the active run is connected. */
export function useVisibleMeta(): MetaPayload {
  const meta = useMeta()
  const connected = useConnected()
  return useMemo(() => visibleMeta(meta, connected), [meta, connected])
}

export function useMetricMap(): Map<string, MetricDef> {
  const meta = useSim((s) => s.meta)
  return useMemo(() => new Map((meta?.metrics ?? []).map((m) => [m.id, m])), [meta])
}

/** Effective weights: the user's stored weights, else the balanced preset from meta. */
export function useWeights(): Weights {
  const meta = useSim((s) => s.meta)
  const stored = usePrefs((s) => s.weights)
  return useMemo(() => {
    if (stored) return stored
    const preset = meta?.presets.find((p) => p.id === 'balanced') ?? meta?.presets[0]
    return preset?.weights ?? {}
  }, [stored, meta])
}

/**
 * Overall and category scores per country for every month, computed from the metric series with the
 * current weights. Changing weights re-scores instantly without any new data.
 */
export function useScores(): ScoresByCountry | null {
  const meta = useSim((s) => s.meta)
  const series = useSim((s) => s.series)
  const weights = useWeights()
  return useMemo(() => (meta ? scoreAllCountries(series.months, series.series, meta, weights) : null), [meta, series, weights])
}

export function useCountryState(id: CountryId): CountryState | undefined {
  return useSim((s) => s.world?.countries[id])
}

export function useCountries(): Record<CountryId, CountryState | undefined> {
  const countries = useSim((s) => s.world?.countries)
  return useMemo(() => Object.fromEntries(COUNTRY_IDS.map((c) => [c, countries?.[c]])) as Record<CountryId, CountryState | undefined>, [countries])
}

export const useCurrentMonth = () => useSim((s) => s.world?.month ?? s.status?.month ?? 0)
export const useStartYear = () => useSim((s) => s.world?.run_config.start_year ?? s.meta?.default_config.start_year ?? 2025)

/** Applies the theme to <html data-theme>. Call once in the shell. */
export function useThemeEffect() {
  const theme = usePrefs((s) => s.theme)
  useEffect(() => {
    document.documentElement.dataset.theme = theme
  }, [theme])
}

import { usePrefs } from '../stores/prefs'
import { CHART_TOKENS, type ChartTokens } from '../lib/tokens'
import type { CountryId } from '../lib/countries'
import type { EChartsOption } from './echarts'

export function useChartTokens(): ChartTokens {
  const theme = usePrefs((s) => s.theme)
  return CHART_TOKENS[theme]
}

export const FONT = '"IBM Plex Sans", system-ui, sans-serif'

/** Circle, square, diamond: a second channel besides color for R, D, L. */
export const COUNTRY_SYMBOL: Record<CountryId, 'circle' | 'rect' | 'diamond'> = { R: 'circle', D: 'rect', L: 'diamond' }

/** Base axis/tooltip styling shared by all charts so they read as one system in both themes. */
export function baseOption(t: ChartTokens): EChartsOption {
  return {
    backgroundColor: 'transparent',
    textStyle: { fontFamily: FONT, color: t.ink2 },
    animationDuration: 350,
    animationDurationUpdate: 250,
    tooltip: {
      backgroundColor: t.tooltipBg, borderColor: t.line, borderWidth: 1, padding: [8, 10], extraCssText: 'border-radius:10px;box-shadow:0 8px 24px rgba(0,0,0,.25);backdrop-filter:blur(8px);',
      textStyle: { color: t.ink, fontFamily: FONT, fontSize: 12 }, confine: true,
    },
  }
}

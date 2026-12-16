import type { CountryId } from './countries'
import type { Theme } from '../stores/prefs'

/** Mirror of the CSS variables for places that cannot use var() (canvas charts). Keep in sync with index.css. */
export interface ChartTokens {
  ink: string
  ink2: string
  ink3: string
  grid: string
  line: string
  surface: string
  accent: string
  shock: string
  tooltipBg: string
  country: Record<CountryId, string>
  countryInk: Record<CountryId, string>
  good: string
  warn: string
  bad: string
}

export const CHART_TOKENS: Record<Theme, ChartTokens> = {
  dark: {
    ink: '#e7edf3', ink2: '#9aa9b9', ink3: '#6f7e8e', grid: 'rgba(150,178,205,0.10)', line: 'rgba(150,178,205,0.26)', surface: '#121a24', accent: '#62c4b5',
    shock: 'rgba(150,178,205,0.10)', tooltipBg: 'rgba(14,20,28,0.96)',
    country: { R: '#d64545', D: '#3b6fd6', L: '#e3b23c' }, countryInk: { R: '#f0827c', D: '#7ea6f2', L: '#e8bd57' },
    good: '#5cc28a', warn: '#e0a24a', bad: '#ec6f6f',
  },
  light: {
    ink: '#121a23', ink2: '#455566', ink3: '#6a7a8a', grid: 'rgba(30,50,75,0.09)', line: 'rgba(30,50,75,0.26)', surface: '#fbfcfd', accent: '#0e7a6e',
    shock: 'rgba(30,50,75,0.07)', tooltipBg: 'rgba(255,255,255,0.97)',
    country: { R: '#c23b3b', D: '#2f5fc4', L: '#9a6f06' }, countryInk: { R: '#b02f2f', D: '#2a55b3', L: '#7d5a05' },
    good: '#1f8a55', warn: '#9a6200', bad: '#c0392b',
  },
}

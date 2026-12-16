import type { CountryState } from '../types/contracts'

export type CountryId = CountryState['id']

/** Always render in this order, with equal visual weight. */
export const COUNTRY_IDS: readonly CountryId[] = ['R', 'D', 'L'] as const

export const COUNTRY_NAMES: Record<CountryId, string> = {
  R: 'Country R',
  D: 'Country D',
  L: 'Country L',
}

export const PARTY_NAMES: Record<CountryId, string> = {
  R: 'Republicans',
  D: 'Democrats',
  L: 'Libertarians',
}

/** CSS custom property names (theme aware). Use `var(--c-R)` for marks, `var(--c-R-ink)` for text. */
export const countryMark = (c: CountryId) => `var(--c-${c})`
export const countryInk = (c: CountryId) => `var(--c-${c}-ink)`
export const countrySoft = (c: CountryId) => `var(--c-${c}-soft)`

export const isCountryId = (v: unknown): v is CountryId => v === 'R' || v === 'D' || v === 'L'

/** Brand hexes from the spec, for places CSS variables cannot reach (kept in sync with index.css). */
export const COUNTRY_HEX: Record<'dark' | 'light', Record<CountryId, string>> = {
  dark: { R: '#d64545', D: '#3b6fd6', L: '#e3b23c' },
  light: { R: '#c23b3b', D: '#2f5fc4', L: '#9a6f06' },
}

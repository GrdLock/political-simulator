const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

export const START_YEAR = 2025

/** Month 0 is the baseline; month m (1-based) is the m-th simulated month, so month 12 is December of year 1. */
export function calendarOf(month: number, startYear = START_YEAR) {
  if (month <= 0) return { year: startYear, moy: 1, yearIndex: 0, baseline: true }
  const i = month - 1
  return { year: startYear + Math.floor(i / 12), moy: (i % 12) + 1, yearIndex: Math.floor(i / 12) + 1, baseline: false }
}

export function monthLabel(month: number, startYear = START_YEAR) {
  const c = calendarOf(month, startYear)
  return c.baseline ? 'Baseline' : `${MONTHS[c.moy - 1]} ${c.year}`
}

export function yearLabel(month: number, startYear = START_YEAR) {
  return String(calendarOf(month, startYear).year)
}

export const monthName = (moy: number) => MONTHS[(moy - 1 + 12) % 12]

/** Fraction of the current simulated year elapsed, 0..1. */
export function yearProgress(month: number, monthProgress = 0) {
  if (month <= 0) return 0
  const within = ((month - 1) % 12) + Math.min(Math.max(monthProgress, 0), 1)
  return within / 12
}

export function dateToMonthLabel(iso: string) {
  const [y, m] = iso.split('-').map(Number)
  if (!y || !m) return iso
  return `${MONTHS[m - 1]} ${y}`
}

export function formatDuration(totalSeconds: number) {
  const s = Math.max(0, Math.round(totalSeconds))
  if (s < 60) return `${s}s`
  const m = Math.floor(s / 60)
  return m < 60 ? `${m}m ${s % 60}s` : `${Math.floor(m / 60)}h ${m % 60}m`
}

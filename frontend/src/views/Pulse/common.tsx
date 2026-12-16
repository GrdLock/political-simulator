import { CountryGlyph, SegmentedControl } from '../../components'
import { COUNTRY_IDS, type CountryId } from '../../lib/countries'

/** R, D, L switch in fixed order. Shared by the per-country views in this folder set. */
export function CountrySwitch({ value, onChange }: { value: CountryId; onChange: (c: CountryId) => void }) {
  return (
    <SegmentedControl
      label="Country"
      value={value}
      onChange={onChange}
      options={COUNTRY_IDS.map((c) => ({ value: c, label: <span className="inline-flex items-center gap-1.5"><CountryGlyph country={c} />{c}</span>, title: `Country ${c}` }))}
    />
  )
}

export const sentence = (s: string) => (s ? s.charAt(0).toUpperCase() + s.slice(1).replace(/_/g, ' ') : s)

/** Neutral categorical colors for issue series (not tied to a country). Fixed order. */
export const ISSUE_COLORS: Record<'dark' | 'light', string[]> = {
  dark: ['#00a888', '#9887ef', '#e76624', '#e24d8b', '#0aac23', '#d28e05', '#338ced'],
  light: ['#00b894', '#6a4ce2', '#f47230', '#ee7fac', '#008a17', '#f2a600', '#257de0'],
}

export const INPUT_CLASS = 'h-8 w-full rounded-lg border border-line-strong bg-raised/70 pl-8 pr-2 text-sm text-ink placeholder:text-ink-3'

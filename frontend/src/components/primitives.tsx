import { forwardRef, useEffect, useId, useRef, useState, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes } from 'react'
import { createPortal } from 'react-dom'
import { AnimatePresence, LayoutGroup, motion } from 'framer-motion'
import { AlertTriangle, ChevronDown, Inbox, X } from 'lucide-react'
import { cn } from '../lib/cn'
import { COUNTRY_NAMES, type CountryId } from '../lib/countries'
import type { Faction } from '../types/contracts'

/* ---------- Card ---------- */
interface CardProps {
  title?: ReactNode
  subtitle?: ReactNode
  action?: ReactNode
  /** Draws a thin country-colored rule on the left edge. */
  country?: CountryId
  className?: string
  bodyClassName?: string
  children?: ReactNode
  as?: 'section' | 'div' | 'article'
}

export function Card({ title, subtitle, action, country, className, bodyClassName, children, as: Tag = 'section' }: CardProps) {
  return (
    <Tag className={cn('glass relative overflow-hidden', className)}>
      {country && <span aria-hidden className="absolute inset-y-0 left-0 w-[3px]" style={{ background: `var(--c-${country})` }} />}
      {(title || action) && (
        <header className="flex items-start justify-between gap-3 px-4 pt-3.5">
          <div className="min-w-0">
            {title && <h2 className="truncate text-base font-semibold text-ink">{title}</h2>}
            {subtitle && <p className="mt-0.5 text-xs text-ink-2">{subtitle}</p>}
          </div>
          {action && <div className="shrink-0">{action}</div>}
        </header>
      )}
      <div className={cn('p-4', title || action ? 'pt-3' : '', bodyClassName)}>{children}</div>
    </Tag>
  )
}

/* ---------- Stat ---------- */
interface StatProps {
  label: ReactNode
  value: ReactNode
  unit?: ReactNode
  delta?: ReactNode
  deltaTone?: 'good' | 'bad' | 'neutral'
  hint?: ReactNode
  size?: 'md' | 'lg'
  className?: string
}

export function Stat({ label, value, unit, delta, deltaTone = 'neutral', hint, size = 'md', className }: StatProps) {
  const tone = deltaTone === 'good' ? 'text-good' : deltaTone === 'bad' ? 'text-bad' : 'text-ink-2'
  return (
    <div className={cn('min-w-0', className)}>
      <div className="text-xs text-ink-2">{label}</div>
      <div className="mt-0.5 flex items-baseline gap-1.5">
        <span className={cn('num font-medium tracking-tight text-ink', size === 'lg' ? 'text-3xl' : 'text-xl')}>{value}</span>
        {unit && <span className="text-xs text-ink-3">{unit}</span>}
        {delta !== undefined && <span className={cn('num text-xs font-medium', tone)}>{delta}</span>}
      </div>
      {hint && <div className="mt-0.5 text-xs text-ink-3">{hint}</div>}
    </div>
  )
}

/* ---------- Badge ---------- */
type Tone = 'neutral' | 'accent' | 'good' | 'warn' | 'bad' | CountryId
const TONES: Record<Tone, string> = {
  neutral: 'bg-sunken text-ink-2 border-line',
  accent: 'bg-accent-soft text-accent-ink border-transparent',
  good: 'bg-good/15 text-good border-transparent',
  warn: 'bg-warn/15 text-warn border-transparent',
  bad: 'bg-bad/15 text-bad border-transparent',
  R: 'bg-ctry-r-soft text-ctry-r-ink border-transparent',
  D: 'bg-ctry-d-soft text-ctry-d-ink border-transparent',
  L: 'bg-ctry-l-soft text-ctry-l-ink border-transparent',
}

export function Badge({ tone = 'neutral', children, className, title }: { tone?: Tone; children: ReactNode; className?: string; title?: string }) {
  return (
    <span title={title} className={cn('inline-flex items-center gap-1 whitespace-nowrap rounded-full border px-2 py-0.5 text-xs font-medium leading-4', TONES[tone], className)}>
      {children}
    </span>
  )
}

/* ---------- CountryTag / FactionTag ---------- */
/** Circle for R, square for D, diamond for L: identity never depends on color alone. */
export function CountryGlyph({ country, size = 10 }: { country: CountryId; size?: number }) {
  const common = { width: size, height: size, viewBox: '0 0 10 10', 'aria-hidden': true as const, style: { color: `var(--c-${country})` } }
  return (
    <svg {...common} className="shrink-0">
      {country === 'R' && <circle cx="5" cy="5" r="4.5" fill="currentColor" />}
      {country === 'D' && <rect x="0.5" y="0.5" width="9" height="9" rx="1.5" fill="currentColor" />}
      {country === 'L' && <path d="M5 0 10 5 5 10 0 5Z" fill="currentColor" />}
    </svg>
  )
}

export function CountryTag({ country, full, className }: { country: CountryId; full?: boolean; className?: string }) {
  return (
    <span className={cn('inline-flex items-center gap-1.5 text-sm font-medium', className)} style={{ color: `var(--c-${country}-ink)` }}>
      <CountryGlyph country={country} />
      {full ? COUNTRY_NAMES[country] : country}
    </span>
  )
}

export function FactionTag({ faction, className }: { faction: Pick<Faction, 'short' | 'color' | 'party'>; className?: string }) {
  return (
    <span className={cn('inline-flex items-center gap-1.5 rounded-md border border-line bg-sunken px-1.5 py-0.5 text-xs text-ink', className)}>
      <span aria-hidden className="h-2 w-2 rounded-[3px]" style={{ background: faction.color }} />
      {faction.short}
    </span>
  )
}

/* ---------- Button ---------- */
interface BtnProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: 'primary' | 'secondary' | 'ghost' | 'danger'
  size?: 'sm' | 'md'
}
export const Button = forwardRef<HTMLButtonElement, BtnProps>(function Button({ variant = 'secondary', size = 'md', className, ...rest }, ref) {
  const v = {
    primary: 'bg-accent text-[#06201c] hover:brightness-110 border-transparent font-semibold',
    secondary: 'bg-raised/70 text-ink border-line-strong hover:bg-raised',
    ghost: 'bg-transparent text-ink-2 border-transparent hover:bg-sunken hover:text-ink',
    danger: 'bg-bad/15 text-bad border-transparent hover:bg-bad/25',
  }[variant]
  return (
    <button
      ref={ref}
      {...rest}
      className={cn('inline-flex items-center justify-center gap-1.5 rounded-lg border transition-colors disabled:cursor-not-allowed disabled:opacity-45', size === 'sm' ? 'h-7 px-2.5 text-xs' : 'h-8 px-3 text-sm', v, className)}
    />
  )
})

/* ---------- Tabs ---------- */
export function Tabs<T extends string>({ tabs, value, onChange, className, id = 'tabs' }: { tabs: { id: T; label: ReactNode }[]; value: T; onChange: (v: T) => void; className?: string; id?: string }) {
  return (
    <LayoutGroup id={id}>
      <div role="tablist" className={cn('flex gap-1 border-b border-line', className)}>
        {tabs.map((t) => (
          <button
            key={t.id} role="tab" aria-selected={value === t.id} onClick={() => onChange(t.id)}
            className={cn('relative px-3 py-2 text-sm transition-colors', value === t.id ? 'text-ink' : 'text-ink-2 hover:text-ink')}
          >
            {t.label}
            {value === t.id && <motion.span layoutId="tab-underline" className="absolute inset-x-2 -bottom-px h-0.5 rounded-full bg-accent" />}
          </button>
        ))}
      </div>
    </LayoutGroup>
  )
}

/* ---------- SegmentedControl ---------- */
export function SegmentedControl<T extends string | number>({ options, value, onChange, size = 'md', label, className }: { options: { value: T; label: ReactNode; title?: string }[]; value: T; onChange: (v: T) => void; size?: 'sm' | 'md'; label?: string; className?: string }) {
  const gid = useId()
  return (
    <LayoutGroup id={gid}>
      <div role="radiogroup" aria-label={label} className={cn('inline-flex rounded-lg border border-line bg-sunken p-0.5', className)}>
        {options.map((o) => {
          const on = o.value === value
          return (
            <button
              key={String(o.value)} role="radio" aria-checked={on} title={o.title} onClick={() => onChange(o.value)}
              className={cn('relative rounded-md px-2.5 transition-colors', size === 'sm' ? 'h-6 text-xs' : 'h-7 text-sm', on ? 'text-ink' : 'text-ink-2 hover:text-ink')}
            >
              {on && <motion.span layoutId="seg" transition={{ duration: 0.18 }} className="absolute inset-0 rounded-md border border-line-strong bg-raised shadow-sm" />}
              <span className="relative">{o.label}</span>
            </button>
          )
        })}
      </div>
    </LayoutGroup>
  )
}

/* ---------- Skeleton / EmptyState / ErrorState ---------- */
export const Skeleton = ({ className }: { className?: string }) => <div aria-hidden className={cn('skeleton h-4 w-full', className)} />

export function EmptyState({ title, description, action, icon, className }: { title: string; description?: ReactNode; action?: ReactNode; icon?: ReactNode; className?: string }) {
  return (
    <div className={cn('flex flex-col items-center justify-center gap-2 px-6 py-10 text-center', className)}>
      <div className="text-ink-3">{icon ?? <Inbox size={26} strokeWidth={1.5} />}</div>
      <p className="text-base font-medium text-ink">{title}</p>
      {description && <p className="max-w-sm text-sm text-ink-2">{description}</p>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  )
}

export function ErrorState({ title = 'Something went wrong', message, onRetry, className }: { title?: string; message?: ReactNode; onRetry?: () => void; className?: string }) {
  return (
    <div role="alert" className={cn('flex flex-col items-center justify-center gap-2 px-6 py-10 text-center', className)}>
      <AlertTriangle size={26} strokeWidth={1.5} className="text-bad" />
      <p className="text-base font-medium text-ink">{title}</p>
      {message && <p className="max-w-md text-sm text-ink-2">{message}</p>}
      {onRetry && <Button className="mt-2" onClick={onRetry}>Try again</Button>}
    </div>
  )
}

/* ---------- Tooltip ---------- */
export function Tooltip({ content, children, side = 'top' }: { content: ReactNode; children: ReactNode; side?: 'top' | 'bottom' }) {
  const [pos, setPos] = useState<{ x: number; y: number } | null>(null)
  const ref = useRef<HTMLSpanElement>(null)
  const id = useId()
  const show = () => {
    const r = ref.current?.getBoundingClientRect()
    if (r) setPos({ x: r.left + r.width / 2, y: side === 'top' ? r.top - 8 : r.bottom + 8 })
  }
  return (
    <span ref={ref} className="inline-flex" onMouseEnter={show} onMouseLeave={() => setPos(null)} onFocus={show} onBlur={() => setPos(null)} aria-describedby={pos ? id : undefined}>
      {children}
      {pos && createPortal(
        <div id={id} role="tooltip" className="pointer-events-none fixed z-[100] max-w-xs rounded-lg border border-line-strong bg-solid px-2.5 py-1.5 text-xs text-ink shadow-lg" style={{ left: pos.x, top: pos.y, transform: `translate(-50%, ${side === 'top' ? '-100%' : '0'})` }}>
          {content}
        </div>,
        document.body,
      )}
    </span>
  )
}

/* ---------- Slider ---------- */
interface SliderProps extends Omit<InputHTMLAttributes<HTMLInputElement>, 'onChange' | 'value'> {
  value: number
  onChange: (v: number) => void
  label?: ReactNode
  display?: ReactNode
}
export function Slider({ value, onChange, label, display, min = 0, max = 100, step = 1, className, ...rest }: SliderProps) {
  const pct = ((value - Number(min)) / (Number(max) - Number(min))) * 100
  return (
    <label className={cn('block', className)}>
      {(label || display !== undefined) && (
        <span className="mb-1 flex items-baseline justify-between text-xs text-ink-2">
          <span>{label}</span>
          <span className="num text-ink">{display ?? value}</span>
        </span>
      )}
      <input
        type="range" min={min} max={max} step={step} value={value} onChange={(e) => onChange(Number(e.target.value))}
        className="polsim-range h-4 w-full cursor-pointer appearance-none bg-transparent" style={{ ['--pct' as string]: `${pct}%` }} {...rest}
      />
    </label>
  )
}

/* ---------- Select ---------- */
export function Select({ className, children, ...rest }: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <span className={cn('relative inline-flex', className)}>
      <select {...rest} className="h-8 w-full cursor-pointer appearance-none rounded-lg border border-line-strong bg-raised/70 pl-2.5 pr-7 text-sm text-ink hover:bg-raised">
        {children}
      </select>
      <ChevronDown size={14} className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 text-ink-3" />
    </span>
  )
}

/* ---------- Drawer / Dialog ---------- */
function useEscape(open: boolean, onClose: () => void) {
  useEffect(() => {
    if (!open) return
    const h = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  }, [open, onClose])
}

export function Drawer({ open, onClose, title, children, width = 520 }: { open: boolean; onClose: () => void; title: ReactNode; children: ReactNode; width?: number }) {
  useEscape(open, onClose)
  const panel = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (open) panel.current?.focus()
  }, [open])
  return createPortal(
    <AnimatePresence>
      {open && (
        <div className="fixed inset-0 z-50">
          <motion.div className="absolute inset-0 bg-black/45" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={onClose} />
          <motion.aside
            ref={panel} tabIndex={-1} role="dialog" aria-modal="true" aria-label={typeof title === 'string' ? title : undefined}
            className="absolute inset-y-0 right-0 flex max-w-full flex-col border-l border-line-strong bg-solid shadow-2xl outline-none" style={{ width }}
            initial={{ x: 48, opacity: 0 }} animate={{ x: 0, opacity: 1 }} exit={{ x: 48, opacity: 0 }} transition={{ duration: 0.2, ease: [0.22, 0.8, 0.3, 1] }}
          >
            <header className="flex items-center justify-between gap-3 border-b border-line px-5 py-3.5">
              <h2 className="min-w-0 truncate text-lg font-semibold">{title}</h2>
              <Button variant="ghost" size="sm" onClick={onClose} aria-label="Close"><X size={16} /></Button>
            </header>
            <div className="scroll-thin min-h-0 flex-1 overflow-y-auto p-5">{children}</div>
          </motion.aside>
        </div>
      )}
    </AnimatePresence>,
    document.body,
  )
}

export function Dialog({ open, onClose, title, children, footer, width = 520 }: { open: boolean; onClose: () => void; title: ReactNode; children: ReactNode; footer?: ReactNode; width?: number }) {
  useEscape(open, onClose)
  return createPortal(
    <AnimatePresence>
      {open && (
        <div className="fixed inset-0 z-50 grid place-items-center p-4">
          <motion.div className="absolute inset-0 bg-black/50" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={onClose} />
          <motion.div
            role="dialog" aria-modal="true" className="relative flex max-h-[90vh] w-full flex-col rounded-2xl border border-line-strong bg-solid shadow-2xl" style={{ maxWidth: width }}
            initial={{ y: 10, opacity: 0, scale: 0.98 }} animate={{ y: 0, opacity: 1, scale: 1 }} exit={{ y: 6, opacity: 0 }} transition={{ duration: 0.18 }}
          >
            <header className="flex items-center justify-between border-b border-line px-5 py-3.5">
              <h2 className="text-lg font-semibold">{title}</h2>
              <Button variant="ghost" size="sm" onClick={onClose} aria-label="Close"><X size={16} /></Button>
            </header>
            <div className="scroll-thin min-h-0 flex-1 overflow-y-auto p-5">{children}</div>
            {footer && <footer className="flex justify-end gap-2 border-t border-line px-5 py-3">{footer}</footer>}
          </motion.div>
        </div>
      )}
    </AnimatePresence>,
    document.body,
  )
}

/* ---------- Popover (anchored, closes on outside click) ---------- */
export function Popover({ trigger, children, align = 'right', width = 340 }: { trigger: (p: { open: boolean; toggle: () => void }) => ReactNode; children: ReactNode; align?: 'left' | 'right'; width?: number }) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const down = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setOpen(false)
    const key = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('mousedown', down)
    document.addEventListener('keydown', key)
    return () => { document.removeEventListener('mousedown', down); document.removeEventListener('keydown', key) }
  }, [open])
  return (
    <div ref={ref} className="relative">
      {trigger({ open, toggle: () => setOpen((o) => !o) })}
      <AnimatePresence>
        {open && (
          <motion.div
            initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -4 }} transition={{ duration: 0.14 }}
            className={cn('absolute top-full z-40 mt-2 whitespace-normal rounded-xl border border-line-strong bg-solid p-3 shadow-xl', align === 'right' ? 'right-0' : 'left-0')} style={{ width }}
          >
            {children}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}

/* ---------- Toggle ---------- */
export function Toggle({ checked, onChange, label, id, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: ReactNode; id?: string; disabled?: boolean }) {
  return (
    <label className={cn('inline-flex items-center gap-2 text-sm text-ink', disabled ? 'cursor-not-allowed opacity-55' : 'cursor-pointer')}>
      <button
        id={id} type="button" role="switch" aria-checked={checked} disabled={disabled} onClick={() => onChange(!checked)}
        className={cn('relative h-5 w-9 rounded-full border transition-colors', checked ? 'border-transparent bg-accent' : 'border-line-strong bg-sunken')}
      >
        <span className={cn('absolute top-0.5 h-3.5 w-3.5 rounded-full bg-white shadow transition-all', checked ? 'left-[18px]' : 'left-0.5')} />
      </button>
      {label}
    </label>
  )
}

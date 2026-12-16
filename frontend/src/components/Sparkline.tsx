interface Props {
  data: number[]
  color: string
  width?: number
  height?: number
  /** Optional reference value drawn as a thin dashed line. */
  baseline?: number
  className?: string
  label?: string
}

/** Tiny dependency-free SVG sparkline with a 2px line and an end dot ringed in the surface color. */
export function Sparkline({ data, color, width = 120, height = 32, baseline, className, label }: Props) {
  const pts = data.map((v, i) => [i, v] as const).filter(([, v]) => Number.isFinite(v))
  if (pts.length < 2) return <svg width={width} height={height} className={className} role="img" aria-label={label ?? 'No trend yet'} />
  const vals = pts.map(([, v]) => v)
  let lo = Math.min(...vals, baseline ?? Infinity)
  let hi = Math.max(...vals, baseline ?? -Infinity)
  if (hi - lo < 1e-6) { lo -= 1; hi += 1 }
  const pad = 4
  const x = (i: number) => pad + (i / (data.length - 1)) * (width - pad * 2)
  const y = (v: number) => height - pad - ((v - lo) / (hi - lo)) * (height - pad * 2)
  const d = pts.map(([i, v], k) => `${k ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ')
  const [li, lv] = pts[pts.length - 1]
  return (
    <svg width={width} height={height} className={className} role="img" aria-label={label ?? 'Trend'}>
      {baseline !== undefined && <line x1={pad} x2={width - pad} y1={y(baseline)} y2={y(baseline)} stroke="var(--ink-3)" strokeWidth={1} strokeDasharray="2 3" opacity={0.6} />}
      <path d={d} fill="none" stroke={color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
      <circle cx={x(li)} cy={y(lv)} r={3.5} fill={color} stroke="var(--surface-solid)" strokeWidth={2} />
    </svg>
  )
}

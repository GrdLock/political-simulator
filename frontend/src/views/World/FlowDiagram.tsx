import { useMemo, useRef, useState } from 'react'
import { formatNumber } from '../../lib/format'
import { NODE_IDS, NODE_NAMES, netMigration, tradeOf, type NodeId } from '../../lib/world'
import type { BilateralFlow } from '../../types/contracts'
import type { CountryId } from '../../lib/countries'

export type FlowKind = 'trade' | 'migration'

export const flowValue = (f: BilateralFlow, kind: FlowKind) => (kind === 'trade' ? f.exports : f.migrants)
export const formatFlow = (v: number, kind: FlowKind) => (kind === 'trade' ? `$${formatNumber(v, 1)} bn` : `${formatNumber(v, 1)} thousand`)

const W = 600
const H = 380
const R = 27
const POS: Record<NodeId, { x: number; y: number }> = { W: { x: 300, y: 58 }, R: { x: 84, y: 214 }, D: { x: 516, y: 214 }, L: { x: 300, y: 314 } }
const markOf = (n: NodeId) => (n === 'W' ? 'var(--ink-3)' : `var(--c-${n})`)

interface Arc { key: string; f: BilateralFlow; d: string; head: string; mid: { x: number; y: number }; width: number; v: number }

function norm(x: number, y: number) {
  const l = Math.hypot(x, y) || 1
  return { x: x / l, y: y / l }
}

/** A directed link drawn as a curve that bulges to the right of travel, so the two directions of a pair never overlap. */
function buildArc(f: BilateralFlow, v: number, max: number): Arc {
  const a = POS[f.source]
  const b = POS[f.target]
  const dx = b.x - a.x
  const dy = b.y - a.y
  const len = Math.hypot(dx, dy)
  const nx = -dy / len
  const ny = dx / len
  const width = 1.5 + 11.5 * (v / max)
  const head = 8 + width * 0.9
  const c = { x: (a.x + b.x) / 2 + nx * len * 0.2, y: (a.y + b.y) / 2 + ny * len * 0.2 }
  const sdir = norm(c.x - a.x, c.y - a.y)
  const edir = norm(b.x - c.x, b.y - c.y)
  const p0 = { x: a.x + sdir.x * (R + 4), y: a.y + sdir.y * (R + 4) }
  const tip = { x: b.x - edir.x * (R + 5), y: b.y - edir.y * (R + 5) }
  const p2 = { x: tip.x - edir.x * head * 0.85, y: tip.y - edir.y * head * 0.85 }
  const hw = head * 0.55
  const l = { x: tip.x - edir.x * head - edir.y * hw, y: tip.y - edir.y * head + edir.x * hw }
  const r = { x: tip.x - edir.x * head + edir.y * hw, y: tip.y - edir.y * head - edir.x * hw }
  const p = (q: { x: number; y: number }) => `${q.x.toFixed(1)} ${q.y.toFixed(1)}`
  return {
    key: `${f.source}-${f.target}`, f, v, width,
    d: `M${p(p0)} Q${p(c)} ${p(p2)}`,
    head: `${p(tip)} ${p(l)} ${p(r)}`.replace(/(\S+) (\S+)/g, '$1,$2'),
    mid: { x: 0.25 * p0.x + 0.5 * c.x + 0.25 * p2.x, y: 0.25 * p0.y + 0.5 * c.y + 0.25 * p2.y },
  }
}

function NodeShape({ id }: { id: NodeId }) {
  const { x, y } = POS[id]
  const fill = 'var(--surface-solid)'
  if (id === 'W') return <circle cx={x} cy={y} r={R} fill={fill} stroke="var(--ink-3)" strokeWidth={2} strokeDasharray="5 4" />
  if (id === 'R') return <circle cx={x} cy={y} r={R} fill={fill} stroke={markOf(id)} strokeWidth={3} />
  if (id === 'D') return <rect x={x - R} y={y - R} width={R * 2} height={R * 2} rx={6} fill={fill} stroke={markOf(id)} strokeWidth={3} />
  return <path d={`M${x} ${y - R - 5} L${x + R + 5} ${y} L${x} ${y + R + 5} L${x - R - 5} ${y}Z`} fill={fill} stroke={markOf(id)} strokeWidth={3} strokeLinejoin="round" />
}

interface Props { flows: BilateralFlow[]; kind: FlowKind; monthText: string }

/**
 * Four nodes (R, D, L, outside world) joined by directed links. Width is proportional to volume; the arrowhead gives direction.
 * Values appear on hover or keyboard focus; the same numbers are in the table beside it.
 */
export function FlowDiagram({ flows, kind, monthText }: Props) {
  const box = useRef<HTMLDivElement>(null)
  const [hover, setHover] = useState<{ key: string; x: number; y: number; w: number } | null>(null)
  const { arcs, max } = useMemo(() => {
    const live = flows.filter((f) => f.source !== f.target && flowValue(f, kind) > 0.0001)
    const mx = Math.max(...live.map((f) => flowValue(f, kind)), 0.0001)
    return { arcs: live.map((f) => buildArc(f, flowValue(f, kind), mx)).sort((a, b) => b.v - a.v), max: mx }
  }, [flows, kind])
  const active = hover ? arcs.find((a) => a.key === hover.key) : undefined

  const place = (a: Arc, px?: { x: number; y: number }) => {
    const r = box.current?.getBoundingClientRect()
    if (!r) return { x: 0, y: 0, w: 400 }
    if (px) return { x: px.x - r.left, y: px.y - r.top, w: r.width }
    return { x: (a.mid.x / W) * r.width, y: (a.mid.y / H) * r.height, w: r.width }
  }
  const nodeNote = (id: NodeId) => {
    if (id === 'W') return null
    const c = id as CountryId
    if (kind === 'trade') {
      const t = tradeOf(flows, c)
      return `Net ${t.balance >= 0 ? '+' : '−'}$${formatNumber(Math.abs(t.balance), 1)} bn`
    }
    const n = netMigration(flows, c)
    return `Net ${n >= 0 ? '+' : '−'}${formatNumber(Math.abs(n), 1)} thousand`
  }

  return (
    <div ref={box} className="relative mx-auto w-full max-w-[620px]" onPointerLeave={() => setHover(null)}>
      <svg viewBox={`0 0 ${W} ${H}`} className="block w-full" role="group" aria-label={`${kind === 'trade' ? 'Trade' : 'Migration'} flows between Country R, Country D, Country L and the outside world, ${monthText}. The same values are in the table.`}>
        {arcs.map((a) => {
          const dim = hover && hover.key !== a.key
          const col = markOf(a.f.source)
          return (
            <g
              key={a.key} tabIndex={0} opacity={dim ? 0.2 : 1} className="outline-none"
              aria-label={`${NODE_NAMES[a.f.source]} to ${NODE_NAMES[a.f.target]}: ${formatFlow(a.v, kind)} ${kind === 'trade' ? 'in exports' : 'in migrants'} per year`}
              onPointerEnter={(e) => setHover({ key: a.key, ...place(a, { x: e.clientX, y: e.clientY }) })}
              onPointerMove={(e) => setHover({ key: a.key, ...place(a, { x: e.clientX, y: e.clientY }) })}
              onFocus={() => setHover({ key: a.key, ...place(a) })} onBlur={() => setHover(null)}
            >
              <path d={a.d} fill="none" stroke="transparent" strokeWidth={Math.max(18, a.width + 10)} />
              <path d={a.d} fill="none" stroke={col} strokeOpacity={0.6} strokeWidth={a.width} />
              <path d={a.d} fill="none" stroke="var(--surface-solid)" strokeOpacity={0.6} strokeWidth={Math.max(1.5, a.width * 0.28)} strokeLinecap="round" strokeDasharray="0.1 14" className="flow-dash" />
              <polygon points={a.head} fill={col} fillOpacity={0.92} />
            </g>
          )
        })}
        {NODE_IDS.map((id) => {
          const { x, y } = POS[id]
          const note = nodeNote(id)
          return (
            <g key={id} aria-hidden>
              <NodeShape id={id} />
              <text x={x} y={y + 5} textAnchor="middle" className="fill-ink text-[15px] font-semibold">{id}</text>
              <text x={x} y={id === 'W' ? y - R - 10 : y + R + 20} textAnchor="middle" className="fill-ink-2 text-[12px]">{NODE_NAMES[id]}</text>
              {note && <text x={x} y={y + R + 35} textAnchor="middle" className="num fill-ink-3 text-[11px]">{note}</text>}
            </g>
          )
        })}
      </svg>
      {active && hover && (
        <div
          role="status" className="pointer-events-none absolute z-10 whitespace-nowrap rounded-lg border border-line-strong bg-solid px-2.5 py-1.5 text-xs shadow-lg"
          style={{ left: Math.max(0, Math.min(hover.x + 12, hover.w - 230)), top: Math.max(0, hover.y - 46) }}
        >
          <div className="font-medium text-ink">{NODE_NAMES[active.f.source]} to {NODE_NAMES[active.f.target]}</div>
          <div className="num text-ink-2">{formatFlow(active.v, kind)} per year</div>
        </div>
      )}
      <p className="mt-1 text-center text-xs text-ink-3">Link width shows volume and the arrowhead shows direction. Largest link: {formatFlow(max, kind)} per year.</p>
    </div>
  )
}

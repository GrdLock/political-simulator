/** Deterministic PRNG helpers for the demo generator (mulberry32). */
export type Rng = ReturnType<typeof makeRng>

export function hashSeed(...parts: (string | number)[]): number {
  let h = 2166136261
  for (const ch of parts.join('|')) {
    h ^= ch.charCodeAt(0)
    h = Math.imul(h, 16777619)
  }
  return h >>> 0
}

export function makeRng(seed: number) {
  let a = seed >>> 0
  const next = () => {
    a = (a + 0x6d2b79f5) >>> 0
    let t = a
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
  const api = {
    next,
    int: (lo: number, hi: number) => lo + Math.floor(next() * (hi - lo + 1)),
    chance: (p: number) => next() < p,
    pick: <T>(arr: readonly T[]): T => arr[Math.floor(next() * arr.length)],
    normal: (mean = 0, sd = 1) => {
      const u = Math.max(next(), 1e-9)
      return mean + sd * Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * next())
    },
    shuffle: <T>(arr: readonly T[]): T[] => {
      const out = arr.slice()
      for (let i = out.length - 1; i > 0; i--) {
        const j = Math.floor(next() * (i + 1))
        ;[out[i], out[j]] = [out[j], out[i]]
      }
      return out
    },
    weighted: <T>(items: readonly T[], weight: (t: T) => number): T => {
      const ws = items.map(weight)
      let r = next() * ws.reduce((a, b) => a + b, 0)
      for (let i = 0; i < items.length; i++) {
        r -= ws[i]
        if (r <= 0) return items[i]
      }
      return items[items.length - 1]
    },
    fork: (label: string | number) => makeRng(hashSeed(seed, label)),
  }
  return api
}

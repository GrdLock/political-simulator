import { describe, expect, it } from 'vitest'
import { niceRange } from './range'

describe('niceRange', () => {
  it('covers the data with limits free of floating-point residue', () => {
    for (let i = 1; i < 400; i++) {
      for (const span of [0, 0.003, 0.07, 0.49, 3.3, 410]) {
        const lo = i * 0.1
        const [a, b] = niceRange(lo, lo + span)
        expect(a).toBeLessThanOrEqual(lo + 1e-9)
        expect(b).toBeGreaterThanOrEqual(lo + span - 1e-9)
        expect(b).toBeGreaterThanOrEqual(a)
        for (const v of [a, b]) expect(String(v).length).toBeLessThan(12)
      }
    }
  })
})

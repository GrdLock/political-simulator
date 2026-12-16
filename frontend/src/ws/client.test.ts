import { describe, expect, it } from 'vitest'
import { backoffMs } from './client'

describe('backoffMs', () => {
  it('grows exponentially and caps at about 10s with jitter', () => {
    expect(backoffMs(0, 0.5)).toBe(500)
    expect(backoffMs(2, 0.5)).toBe(2000)
    expect(backoffMs(10, 0.5)).toBe(10_000)
    expect(backoffMs(10, 1)).toBeLessThanOrEqual(12_500)
  })
})

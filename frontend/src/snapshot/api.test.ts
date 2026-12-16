import { describe, expect, it } from 'vitest'
import { createSnapshotApi, type LawEffects, type ReadBlock, type SnapshotCore } from './api'

const ev = (id: number) => ({ id, type: 'headline', month: 1, payload: {} })
const blocks: Record<string, unknown> = {
  core: { event_pages: [[1, 3], [4, 6], [7, 7]], summary: { run_id: 'r1' }, series: { months: [0, 1], series: { R: { a: [1, 2], b: [3, 4] } } } } as unknown as SnapshotCore,
  attribution: { through_month: 1, actual: { R: { a: [1, 5] } }, without: { 'R-law-1': { country: 'R', values: { a: [1, 3] } } } } satisfies LawEffects,
  'events-0': [1, 2, 3].map(ev), 'events-1': [4, 5, 6].map(ev), 'events-2': [7].map(ev),
}
const read: ReadBlock = async <T>(n: string) => blocks[n] as T
const api = createSnapshotApi(read)

describe('exported page data', () => {
  it('pages the event log across blocks without gaps or repeats', async () => {
    const ids: number[] = []
    let after = 0
    for (;;) {
      const p = await api.runEvents('r1', after, 2)
      ids.push(...p.events.map((e) => e.id))
      if (p.next_after === null) break
      after = p.next_after
    }
    expect(ids).toEqual([1, 2, 3, 4, 5, 6, 7])
    expect((await api.runEvents('r1', 7)).events).toEqual([])
  })

  it('rebuilds law effects from the shared actual history', async () => {
    const a = await api.attribution('R-law-1')
    expect(a.points).toEqual([{ metric: 'a', months: [0, 1], actual: [1, 5], without_law: [1, 3], effect_final: 2 }])
    await expect(api.attribution('nope')).rejects.toThrow()
  })

  it('filters series and refuses changes', async () => {
    expect((await api.series(['b'])).series.R).toEqual({ b: [3, 4] })
    await expect(api.pause()).rejects.toThrow(/exported file/)
  })
})

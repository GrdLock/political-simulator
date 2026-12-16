/** Round chart limits around lo..hi. Rounded again at the end: 24 * 0.1 is 2.4000000000000004, which the chart library rejects. */
export function niceRange(lo: number, hi: number): [number, number] {
  const span = hi - lo || Math.abs(hi) || 1
  const raw = span / 5
  const mag = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw
  const clean = (v: number) => Number(v.toPrecision(12))
  return [clean(Math.floor(clean(lo / step)) * step), clean(Math.ceil(clean(hi / step)) * step)]
}

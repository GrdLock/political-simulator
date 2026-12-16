const KEY = 'polsim.mock'

/** Demo mode: `?mock=1`, `VITE_MOCK=1`, or remembered for the browser session. `?mock=0` turns it off. */
function detect(): boolean {
  if (typeof window === 'undefined') return false
  const q = new URLSearchParams(window.location.search).get('mock')
  try {
    if (q === '1') sessionStorage.setItem(KEY, '1')
    if (q === '0') sessionStorage.removeItem(KEY)
    if (q === '1') return true
    if (q === '0') return false
    if (sessionStorage.getItem(KEY) === '1') return true
  } catch {
    /* storage unavailable */
  }
  return import.meta.env.VITE_MOCK === '1'
}

/** True only in an exported page: one finished run with its data inside the file (`pnpm build:export`). */
export const isSnapshot: boolean = import.meta.env.MODE === 'snapshot'

export const isMock: boolean = !isSnapshot && detect()

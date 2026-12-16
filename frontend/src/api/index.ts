import { httpApi } from './http'
import { isMock } from './mode'
import { snapshotApi } from '../snapshot/api'
import type { Api } from './types'

export { ApiError, type Api, type LlmProfile } from './types'
export { isMock, isSnapshot } from './mode'

/** Loads the demo backend on first use, so production builds fetch it only when demo mode is on. */
const loadMock = () => import('../mock/api').then((m) => m.mockApi)

const lazyMockApi = new Proxy({} as Api, {
  get: (_t, key: string) => async (...args: unknown[]) => {
    const mock = await loadMock()
    return (mock[key as keyof Api] as (...a: unknown[]) => unknown)(...args)
  },
})

/** The one API object views and the command bar use. Resolves to the demo backend in mock mode and to embedded data in an exported page. */
export const api: Api = import.meta.env.MODE === 'snapshot' ? snapshotApi : isMock ? lazyMockApi : httpApi

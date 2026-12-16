import { httpApi } from './http'
import { isMock } from './mode'
import type { Api } from './types'

export { ApiError, type Api, type LlmProfile } from './types'
export { isMock } from './mode'

/** Loads the demo backend on first use, so production builds fetch it only when demo mode is on. */
const loadMock = () => import('../mock/api').then((m) => m.mockApi)

const lazyMockApi = new Proxy({} as Api, {
  get: (_t, key: string) => async (...args: unknown[]) => {
    const mock = await loadMock()
    return (mock[key as keyof Api] as (...a: unknown[]) => unknown)(...args)
  },
})

/** The one API object views and the command bar use. Resolves to the demo backend in mock mode. */
export const api: Api = isMock ? lazyMockApi : httpApi

import { Suspense } from 'react'
import { Outlet } from 'react-router-dom'
import { CommandBar } from './CommandBar'
import { Nav } from './Nav'
import { Banners } from './Banners'
import { Toaster } from './Toaster'
import { ErrorState, Skeleton } from '../components/primitives'
import { useSim } from '../stores/sim'
import { useThemeEffect } from '../hooks'

function Loading() {
  return (
    <div className="grid gap-4 p-5" aria-busy="true" aria-label="Loading">
      <div className="grid grid-cols-3 gap-4"><Skeleton className="h-40" /><Skeleton className="h-40" /><Skeleton className="h-40" /></div>
      <Skeleton className="h-80" />
    </div>
  )
}

export function Shell() {
  useThemeEffect()
  const meta = useSim((s) => s.meta)
  const metaError = useSim((s) => s.metaError)
  const ready = useSim((s) => s.ready)
  return (
    <div className="flex h-full">
      <Nav />
      <div className="flex min-w-0 flex-1 flex-col">
        <CommandBar />
        <main className="scroll-thin min-h-0 flex-1 overflow-y-auto pb-8">
          <Banners />
          {!meta ? (
            metaError ? <ErrorState title="Cannot load the app data" message={metaError} /> : <Loading />
          ) : !ready ? <Loading /> : (
            <Suspense fallback={<Loading />}><Outlet /></Suspense>
          )}
        </main>
      </div>
      <Toaster />
    </div>
  )
}

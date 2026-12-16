import { lazy, type ComponentType, type LazyExoticComponent } from 'react'
import { BookOpen, CalendarClock, ChartLine, Gavel, Globe2, History, Landmark, LayoutDashboard, ScrollText, Users, Vote, type LucideIcon } from 'lucide-react'

export interface ViewDef {
  path: string
  label: string
  icon: LucideIcon
  component: LazyExoticComponent<ComponentType>
}

/**
 * Every routable view. To build a view, replace the file src/views/<Name>/index.tsx (default export a component).
 * Nothing else needs to change.
 */
export const VIEWS: ViewDef[] = [
  { path: '/overview', label: 'Overview', icon: LayoutDashboard, component: lazy(() => import('./Overview')) },
  { path: '/compare', label: 'Compare', icon: ChartLine, component: lazy(() => import('./Compare')) },
  { path: '/world', label: 'World', icon: Globe2, component: lazy(() => import('./World')) },
  { path: '/capitol', label: 'Capitol', icon: Landmark, component: lazy(() => import('./Capitol')) },
  { path: '/laws', label: 'Laws', icon: ScrollText, component: lazy(() => import('./Laws')) },
  { path: '/court', label: 'Supreme Court', icon: Gavel, component: lazy(() => import('./Court')) },
  { path: '/pulse', label: 'Citizen pulse', icon: Users, component: lazy(() => import('./Pulse')) },
  { path: '/elections', label: 'Elections', icon: Vote, component: lazy(() => import('./Elections')) },
  { path: '/events', label: 'Events', icon: CalendarClock, component: lazy(() => import('./Events')) },
  { path: '/methodology', label: 'Methodology', icon: BookOpen, component: lazy(() => import('./Methodology')) },
  { path: '/replay', label: 'Replay', icon: History, component: lazy(() => import('./Replay')) },
]

export const NAV_ITEMS = VIEWS.map(({ path, label, icon }) => ({ path, label, icon }))

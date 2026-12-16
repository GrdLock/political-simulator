import { useEffect } from 'react'
import { BrowserRouter, HashRouter, Navigate, Route, Routes } from 'react-router-dom'
import { Shell } from './shell/Shell'
import { VIEWS } from './views/registry'
import { isSnapshot } from './api'
import { bootstrap } from './ws/bootstrap'

/** An exported page is opened from disk, where only the part after # can hold the route. */
const Router = isSnapshot ? HashRouter : BrowserRouter

export default function App() {
  useEffect(() => bootstrap(), [])
  return (
    <Router>
      <Routes>
        <Route element={<Shell />}>
          <Route index element={<Navigate to="/overview" replace />} />
          {VIEWS.map(({ path, component: C }) => <Route key={path} path={path} element={<C />} />)}
          <Route path="*" element={<Navigate to="/overview" replace />} />
        </Route>
      </Routes>
    </Router>
  )
}

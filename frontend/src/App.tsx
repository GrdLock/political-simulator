import { useEffect } from 'react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { Shell } from './shell/Shell'
import { VIEWS } from './views/registry'
import { bootstrap } from './ws/bootstrap'

export default function App() {
  useEffect(() => bootstrap(), [])
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<Shell />}>
          <Route index element={<Navigate to="/overview" replace />} />
          {VIEWS.map(({ path, component: C }) => <Route key={path} path={path} element={<C />} />)}
          <Route path="*" element={<Navigate to="/overview" replace />} />
        </Route>
      </Routes>
    </BrowserRouter>
  )
}

import { NavLink } from 'react-router-dom'
import { cn } from '../lib/cn'
import { NAV_ITEMS } from '../views/registry'

export function Nav() {
  return (
    <nav aria-label="Views" className="flex w-14 shrink-0 flex-col border-r border-line bg-[var(--sunken)] min-[1440px]:w-52">
      <div className="flex h-[60px] items-center gap-2.5 px-4">
        <span aria-hidden className="grid h-7 w-7 shrink-0 grid-cols-3 gap-[2px] overflow-hidden rounded-md">
          <span className="rounded-full" style={{ background: 'var(--c-R)' }} />
          <span style={{ background: 'var(--c-D)' }} />
          <span className="rotate-45 scale-75" style={{ background: 'var(--c-L)' }} />
        </span>
        <span className="hidden text-lg font-semibold tracking-tight min-[1440px]:block">PolSim</span>
      </div>
      <ul className="flex flex-col gap-0.5 px-2 py-2">
        {NAV_ITEMS.map(({ path, label, icon: Icon }) => (
          <li key={path}>
            <NavLink
              to={path} title={label}
              className={({ isActive }) => cn('relative flex h-9 items-center gap-3 rounded-lg px-2.5 text-sm transition-colors', isActive ? 'bg-accent-soft text-ink' : 'text-ink-2 hover:bg-sunken hover:text-ink')}
            >
              {({ isActive }) => (
                <>
                  {isActive && <span aria-hidden className="absolute inset-y-2 -left-2 w-[3px] rounded-r-full bg-accent" />}
                  <Icon size={17} strokeWidth={1.75} className="shrink-0" />
                  <span className="hidden min-[1440px]:inline">{label}</span>
                </>
              )}
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  )
}

import { NavLink, Outlet } from 'react-router-dom'

const tabs = [
  { to: '/',          label: 'Dashboard', end: true },
  { to: '/simulator', label: 'Simulator', end: false },
  { to: '/reports',   label: 'Reports',   end: false },
]

export default function App() {
  return (
    <div className="flex h-full flex-col">
      <header className="flex items-center gap-6 border-b border-navy-600 bg-navy-800 px-5 py-3">
        <div>
          <h1 className="text-sm font-semibold tracking-wide text-slate-50">SKYGUARD AI</h1>
          <p className="text-[11px] text-slate-400">
            Automatic Weather Station integrity monitoring
          </p>
        </div>
        <nav className="flex gap-1">
          {tabs.map((t) => (
            <NavLink
              key={t.to}
              to={t.to}
              end={t.end}
              className={({ isActive }) =>
                `rounded px-3 py-1.5 text-xs font-medium transition-colors ${
                  isActive
                    ? 'bg-teal-700 text-slate-50'
                    : 'text-slate-400 hover:bg-navy-700 hover:text-slate-200'
                }`
              }
            >
              {t.label}
            </NavLink>
          ))}
        </nav>
      </header>
      <main className="min-h-0 flex-1 overflow-auto">
        <Outlet />
      </main>
    </div>
  )
}

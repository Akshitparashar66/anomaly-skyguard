import { NavLink, Outlet } from 'react-router-dom'
import { LayoutDashboard, Activity, FileText, CloudRain } from 'lucide-react'

const tabs = [
  { to: '/',          label: 'Dashboard', icon: LayoutDashboard, end: true },
  { to: '/simulator', label: 'Simulator', icon: Activity,        end: false },
  { to: '/reports',   label: 'Reports',   icon: FileText,        end: false },
]

export default function App() {
  return (
    <div className="flex h-full bg-background font-sans text-slate-800">
      {/* Sidebar */}
      <aside className="flex w-64 flex-col border-r border-slate-200 bg-surface">
        <div className="flex items-center gap-3 px-6 py-8">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-accent-500 text-white shadow-soft">
            <CloudRain size={24} />
          </div>
          <div>
            <h1 className="text-sm font-bold tracking-wide text-slate-900">SKYGUARD AI</h1>
            <p className="text-[10px] text-slate-500 font-medium">STATION MONITORING</p>
          </div>
        </div>

        <nav className="flex flex-1 flex-col gap-2 px-4 py-4">
          <div className="mb-2 px-2 text-xs font-semibold text-slate-400 uppercase tracking-wider">Menu</div>
          {tabs.map((t) => {
            const Icon = t.icon
            return (
              <NavLink
                key={t.to}
                to={t.to}
                end={t.end}
                className={({ isActive }) =>
                  `flex items-center gap-3 rounded-2xl px-4 py-3 text-sm font-medium transition-all duration-200 ${
                    isActive
                      ? 'bg-accent-500 text-white shadow-soft'
                      : 'text-slate-500 hover:bg-slate-50 hover:text-slate-900'
                  }`
                }
              >
                <Icon size={20} />
                {t.label}
              </NavLink>
            )
          })}
        </nav>
      </aside>

      {/* Main Content Area */}
      <main className="flex min-w-0 flex-1 flex-col">
        {/* Top Header */}
        <header className="flex items-center justify-between px-8 py-6">
          <h2 className="text-2xl font-bold text-slate-900">Weather Dashboard</h2>
          {/* We omit functional features not aligned with project, so no search/profile here per user instruction */}
        </header>

        {/* Scrollable Page Content */}
        <div className="flex-1 overflow-auto px-8 pb-8">
          <Outlet />
        </div>
      </main>
    </div>
  )
}

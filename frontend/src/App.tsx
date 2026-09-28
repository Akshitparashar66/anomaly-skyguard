import { NavLink, Outlet } from 'react-router-dom'
import { Activity, CloudRain, FileText, LayoutDashboard } from 'lucide-react'
import SkyguardProvider from './components/SkyguardProvider'
import SystemStatus from './components/SystemStatus'
import TopBar from './components/TopBar'

const tabs = [
  { to: '/',          label: 'Dashboard', icon: LayoutDashboard, end: true },
  { to: '/simulator', label: 'Simulator', icon: Activity,        end: false },
  { to: '/reports',   label: 'Reports',   icon: FileText,        end: false },
]

export default function App() {
  return (
    <SkyguardProvider>
      <div className="flex h-full bg-background font-sans text-slate-800">
        <aside className="flex w-[76px] shrink-0 flex-col border-r border-slate-200 bg-white lg:w-64">
          <div className="flex h-[72px] items-center gap-3 px-4 lg:px-6">
            <div className="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-blue-600 text-white">
              <CloudRain size={24} strokeWidth={2.2} />
            </div>
            <div className="hidden lg:block">
              <div className="text-[17px] font-bold leading-tight tracking-wide text-slate-900">SKYGUARD AI</div>
              <div className="text-[11px] font-medium tracking-[0.1em] text-slate-500">STATION MONITORING</div>
            </div>
          </div>

          <nav className="flex flex-col gap-1.5 px-3 py-5 lg:px-4">
            {tabs.map(({ to, label, icon: Icon, end }) => (
              <NavLink key={to} to={to} end={end} title={label}
                className={({ isActive }) =>
                  `flex h-12 items-center justify-center gap-3 rounded-xl px-4 text-[15px] font-medium
                   transition-colors lg:justify-start ${
                    isActive ? 'bg-blue-600 text-white shadow-sm'
                             : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'}`}>
                <Icon size={21} />
                <span className="hidden lg:inline">{label}</span>
              </NavLink>
            ))}
          </nav>

          <div className="mt-auto hidden px-4 lg:block">
            <SystemStatus />
          </div>
          <div className="hidden px-6 pb-5 pt-5 lg:block">
            <div className="text-[12px] font-semibold tracking-wide text-slate-700">SKYGUARD AI</div>
            <div className="text-[11px] text-slate-500">v{__APP_VERSION__}</div>
          </div>
        </aside>

        <main className="flex min-w-0 flex-1 flex-col">
          <TopBar />
          <div className="flex-1 overflow-auto p-4">
            <Outlet />
          </div>
        </main>
      </div>
    </SkyguardProvider>
  )
}

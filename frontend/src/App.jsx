import { NavLink, Navigate, Route, Routes, useLocation } from 'react-router-dom'

import ChatbotDrawer from './components/ChatbotDrawer'
import ErrorBoundary from './components/ErrorBoundary'
import Notice from './components/Notice'
import { useAuth } from './context/AuthContext'
import Analysis from './pages/Analysis'
import AuditLog from './pages/AuditLog'
import Cases from './pages/Cases'
import Dashboard from './pages/Dashboard'
import IngestStudio from './pages/IngestStudio'
import Login from './pages/Login'
import Resolution from './pages/Resolution'
import Stats from './pages/Stats'

const NAV = [
  { to: '/', label: 'Workspace', end: true, tag: 'MAP+GRAPH' },
  { to: '/cases', label: 'Case Explorer', tag: 'ISOLATE' },
  { to: '/ingest', label: 'Upload & AI', tag: 'STAGING' },
  { to: '/resolution', label: 'Entity Resolution', tag: 'REVIEW' },
  { to: '/analysis', label: 'Link & Pattern Lab', tag: 'ML+PROB' },
  { to: '/audit', label: 'Blockchain Audit', tag: 'MERKLE' },
  { to: '/stats', label: 'System Telemetry', tag: 'METRICS' },
]

function RequireAuth({ children }) {
  const { user, loading, unreachable, retry } = useAuth()
  const location = useLocation()

  // Wait for /auth/me before deciding. Without this a refresh on any page
  // flashes the login screen even though the token is perfectly good.
  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-900 px-4">
        <Notice tone="loading" title="Signing you in…" className="w-full max-w-sm" />
      </div>
    )
  }
  // Server down while holding a valid token: hold the session and offer a
  // retry, rather than bouncing to login and making them type credentials
  // back in because uvicorn was restarting.
  if (!user && unreachable) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-900 px-4">
        <Notice
          tone="error"
          title="Cannot reach the server"
          className="w-full max-w-sm"
          action={
            <button
              type="button"
              onClick={retry}
              className="mt-1 rounded bg-sky-700 px-3 py-1.5 text-sm text-white hover:bg-sky-600"
            >
              Try again
            </button>
          }
        >
          You are still signed in. The backend is not answering — check that it
          is running on port 8000.
        </Notice>
      </div>
    )
  }
  if (!user) {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />
  }
  return children
}

function Shell({ children }) {
  const { user, logout } = useAuth()
  const location = useLocation()

  return (
    <div className="flex min-h-screen bg-[#060a13] text-slate-200">
      <aside className="hidden w-60 shrink-0 flex-col border-r border-slate-800/80 bg-[#0a101d] md:flex">
        <div className="border-b border-slate-800/80 px-4 py-4">
          <div className="flex items-center gap-2">
            <span className="inline-block h-2.5 w-2.5 rounded-full bg-sky-400 shadow-[0_0_8px_#38bdf8]" />
            <span className="font-mono text-sm font-bold tracking-wider text-white">
              NEXUS // BUREAU
            </span>
          </div>
          <p className="mt-1 font-mono text-[10px] uppercase tracking-widest text-slate-500">
            Central Intelligence Core
          </p>
        </div>

        <nav className="flex-1 space-y-1 p-3">
          {NAV.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) =>
                `flex items-center justify-between rounded-md px-3 py-2 text-xs font-medium transition ${
                  isActive
                    ? 'border border-sky-500/40 bg-sky-950/50 text-sky-200 shadow-inner'
                    : 'border border-transparent text-slate-400 hover:bg-slate-800/50 hover:text-slate-100'
                }`
              }
            >
              <span>{item.label}</span>
              <span className="font-mono text-[9px] tracking-wider text-slate-500">
                {item.tag}
              </span>
            </NavLink>
          ))}
        </nav>

        <div className="border-t border-slate-800/80 p-3 text-xs">
          <div className="rounded-md border border-slate-800 bg-[#060a13] p-2.5">
            <p className="font-mono text-[10px] uppercase tracking-wider text-slate-500">
              Active Clearance
            </p>
            <p className="mt-1 font-medium text-white">{user.username}</p>
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                {user.role}
              </span>
              <span className="rounded bg-sky-950 px-1.5 py-0.5 font-mono text-[10px] text-sky-300">
                {user.agency_code}
              </span>
            </div>
            <button
              type="button"
              onClick={logout}
              className="mt-3 w-full rounded border border-slate-700 py-1 text-xs text-slate-300 hover:bg-slate-800 hover:text-white"
            >
              Sign out
            </button>
          </div>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800/80 bg-[#0a101d]/90 px-5 py-2.5 backdrop-blur">
          <div className="flex items-center gap-3">
            <span className="font-mono text-xs font-semibold text-white md:hidden">
              NEXUS // BUREAU
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-950/40 px-2.5 py-0.5 font-mono text-[10px] text-emerald-300">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
              LIVE SSE SYNC
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-full border border-sky-500/30 bg-sky-950/40 px-2.5 py-0.5 font-mono text-[10px] text-sky-300">
              MERKLE + EVM AUDIT
            </span>
          </div>

          <nav className="flex flex-wrap gap-1 md:hidden">
            {NAV.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={({ isActive }) =>
                  `rounded px-2 py-1 text-xs ${
                    isActive ? 'bg-slate-800 text-white' : 'text-slate-400'
                  }`
                }
              >
                {item.label}
              </NavLink>
            ))}
          </nav>

          <div className="hidden items-center gap-3 font-mono text-[11px] text-slate-400 md:flex">
            <span>AGENCY: {user.agency_code}</span>
            <span>·</span>
            <span>ROLE: {user.role.toUpperCase()}</span>
          </div>
        </header>

        <main className="mx-auto w-full max-w-[1440px] flex-1 px-5 py-6">
          <ErrorBoundary key={location.pathname}>{children}</ErrorBoundary>
        </main>
      </div>
      <ChatbotDrawer />
    </div>
  )
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route
        path="*"
        element={
          <RequireAuth>
            <Shell>
              <Routes>
                <Route path="/" element={<Dashboard />} />
                <Route path="/cases" element={<Cases />} />
                <Route path="/ingest" element={<IngestStudio />} />
                <Route path="/resolution" element={<Resolution />} />
                <Route path="/analysis" element={<Analysis />} />
                <Route path="/audit" element={<AuditLog />} />
                <Route path="/stats" element={<Stats />} />
                <Route path="*" element={<Navigate to="/" replace />} />
              </Routes>
            </Shell>
          </RequireAuth>
        }
      />
    </Routes>
  )
}

import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'

import client from '../api/client'
import Notice, { ErrorStrip } from './Notice'

const STATUS_FILTERS = ['active', 'unreviewed', 'validated', 'dismissed', 'all']

export default function ConnectAndPatterns() {
  const [idA, setIdA] = useState('')
  const [idB, setIdB] = useState('')
  const [connResult, setConnResult] = useState(null)
  const [busyConn, setBusyConn] = useState(false)

  const [rootIds, setRootIds] = useState('')
  const [rootResult, setRootResult] = useState(null)
  const [busyRoot, setBusyRoot] = useState(false)

  const [patterns, setPatterns] = useState([])
  const [trends, setTrends] = useState(null)
  const [statusFilter, setStatusFilter] = useState('active')
  const [loadingPatterns, setLoadingPatterns] = useState(true)
  const [busyPatternId, setBusyPatternId] = useState(null)
  const [error, setError] = useState('')
  const [statusMsg, setStatusMsg] = useState('')

  useEffect(() => {
    let cancelled = false
    Promise.all([
      client.get('/patterns', { params: { status_filter: statusFilter } }),
      client.get('/patterns/trends'),
    ])
      .then(([pRes, tRes]) => {
        if (cancelled) return
        setPatterns(pRes.data)
        setTrends(tRes.data)
      })
      .catch(() => !cancelled && setPatterns([]))
      .finally(() => !cancelled && setLoadingPatterns(false))
    return () => {
      cancelled = true
    }
  }, [statusFilter])

  const checkConnection = (e) => {
    e.preventDefault()
    if (!idA.trim() || !idB.trim()) return
    setBusyConn(true)
    setError('')
    client
      .post('/graph/connect-probability', {
        entity_a_id: Number(idA),
        entity_b_id: Number(idB),
      })
      .then((r) => setConnResult(r.data))
      .catch((err) => setError(err.response?.data?.detail ?? 'Could not compute connection probability.'))
      .finally(() => setBusyConn(false))
  }

  const findRootSubgraph = (e) => {
    e.preventDefault()
    if (!rootIds.trim()) return
    setBusyRoot(true)
    setError('')
    client
      .get('/graph/root-subgraph', { params: { ids: rootIds.trim() } })
      .then((r) => setRootResult(r.data))
      .catch((err) => setError(err.response?.data?.detail ?? 'Root subgraph trace failed.'))
      .finally(() => setBusyRoot(false))
  }

  const refreshPatterns = () => {
    setLoadingPatterns(true)
    setStatusMsg('')
    client
      .post('/patterns/run')
      .then((r) => setPatterns(r.data))
      .catch(() => setError('Pattern detection failed.'))
      .finally(() => setLoadingPatterns(false))
  }

  const reviewPattern = (patternId, action) => {
    setBusyPatternId(patternId)
    setError('')
    setStatusMsg('')
    client
      .post(`/patterns/${patternId}/review`, { action })
      .then((r) => {
        setPatterns((prev) =>
          prev
            .map((p) => (p.id === patternId ? { ...p, status: r.data.status } : p))
            .filter((p) => statusFilter !== 'active' || p.status !== 'dismissed'),
        )
        setStatusMsg(
          action === 'validate'
            ? r.data.created_task_id
              ? 'Pattern validated and promoted to Case Board (Proposed Leads).'
              : 'Pattern validated.'
            : 'Pattern dismissed and recorded in audit log.',
        )
      })
      .catch((err) => setError(err.response?.data?.detail ?? 'Review action failed.'))
      .finally(() => setBusyPatternId(null))
  }

  const maxMonthCount = Math.max(1, ...(trends?.by_month ?? []).map((m) => m.count))

  return (
    <div className="space-y-6">
      {error && <ErrorStrip>{error}</ErrorStrip>}
      {statusMsg && (
        <div className="rounded border border-emerald-700 bg-emerald-950/60 px-4 py-2 text-sm text-emerald-200">
          {statusMsg}
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-2">
        <section className="space-y-3 rounded-lg border border-slate-700 bg-slate-800 p-4">
          <h3 className="text-base font-semibold text-white">
            Connect the Dots: Link Probability &amp; Common Links
          </h3>
          <form onSubmit={checkConnection} className="flex flex-wrap gap-2">
            <input
              type="number"
              value={idA}
              onChange={(e) => setIdA(e.target.value)}
              placeholder="Entity / Incident ID A"
              className="w-40 rounded border border-slate-600 bg-slate-900 px-3 py-1.5 text-sm text-white placeholder:text-slate-500"
            />
            <input
              type="number"
              value={idB}
              onChange={(e) => setIdB(e.target.value)}
              placeholder="Entity / Incident ID B"
              className="w-40 rounded border border-slate-600 bg-slate-900 px-3 py-1.5 text-sm text-white placeholder:text-slate-500"
            />
            <button
              type="submit"
              disabled={busyConn || !idA.trim() || !idB.trim()}
              className="rounded bg-sky-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-sky-600 disabled:opacity-50"
            >
              {busyConn ? 'Computing…' : 'Calculate Probability'}
            </button>
          </form>

          {connResult && (
            <div className="space-y-2 rounded border border-slate-700 bg-slate-900 p-3 text-sm">
              <p className="font-semibold text-white">
                Connection Probability:{' '}
                <span className="text-sky-300">{(connResult.probability * 100).toFixed(1)}%</span>
              </p>
              {connResult.factors?.length > 0 && (
                <ul className="space-y-1 text-xs text-slate-300">
                  {connResult.factors.map((f, i) => (
                    <li key={i}>
                      • <strong>{f.signal.replace(/_/g, ' ')}</strong> (+{(f.contribution * 100).toFixed(1)}%):{' '}
                      {f.detail}
                    </li>
                  ))}
                </ul>
              )}
              {connResult.common?.path_names?.length > 0 && (
                <p className="text-xs text-amber-300">
                  Shortest Path: {connResult.common.path_names.join(' → ')}
                </p>
              )}
              {connResult.common?.shared_neighbours?.length > 0 && (
                <p className="text-xs text-emerald-300">
                  Common Links:{' '}
                  {connResult.common.shared_neighbours
                    .map((n) => `${n.name} (${n.entity_type})`)
                    .join(', ')}
                </p>
              )}
            </div>
          )}
        </section>

        <section className="space-y-3 rounded-lg border border-slate-700 bg-slate-800 p-4">
          <h3 className="text-base font-semibold text-white">
            Multi-Entity Root Connection Tracer (2–5 Nodes)
          </h3>
          <form onSubmit={findRootSubgraph} className="flex flex-wrap gap-2">
            <input
              value={rootIds}
              onChange={(e) => setRootIds(e.target.value)}
              placeholder="Comma-separated IDs (e.g. 12, 18, 25)"
              className="min-w-0 flex-1 rounded border border-slate-600 bg-slate-900 px-3 py-1.5 text-sm text-white placeholder:text-slate-500"
            />
            <button
              type="submit"
              disabled={busyRoot || !rootIds.trim()}
              className="rounded bg-sky-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-sky-600 disabled:opacity-50"
            >
              {busyRoot ? 'Tracing…' : 'Trace Root'}
            </button>
          </form>

          {rootResult && (
            <div className="space-y-2 rounded border border-slate-700 bg-slate-900 p-3 text-xs">
              {!rootResult.found ? (
                <p className="text-slate-400">No connecting path found across these records in your scope.</p>
              ) : (
                <>
                  <p className="font-semibold text-emerald-300">
                    Connecting Subgraph Found ({rootResult.node_ids.length} nodes · {rootResult.edges.length} links)
                  </p>
                  {rootResult.intermediary_names?.length > 0 && (
                    <p className="text-amber-200">
                      Root Intermediaries: {rootResult.intermediary_names.join(', ')}
                    </p>
                  )}
                  <ul className="space-y-1 text-slate-300">
                    {rootResult.edges.map((ed, idx) => (
                      <li key={idx}>
                        • {ed.src_name} — <em>{ed.rel_type}</em> → {ed.dst_name}
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </div>
          )}
        </section>
      </div>

      {trends?.by_month?.length > 0 && (
        <section className="space-y-3 rounded-lg border border-slate-700 bg-slate-800 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-base font-semibold text-white">
              Discover AI: Monthly Crime &amp; Incident Trends ({trends.total_incidents} total)
            </h3>
            <div className="flex flex-wrap gap-1.5 text-xs">
              {trends.by_type.slice(0, 4).map((t) => (
                <span key={t.crime_type} className="rounded bg-slate-900 px-2 py-0.5 text-slate-300">
                  {t.crime_type.replace(/_/g, ' ')}: {t.count}
                </span>
              ))}
            </div>
          </div>
          <div className="flex items-end gap-2 overflow-x-auto pt-2">
            {trends.by_month.map((m) => (
              <div key={m.month} className="flex min-w-14 flex-1 flex-col items-center gap-1">
                <span className="font-mono text-[11px] text-sky-300">{m.count}</span>
                <div className="flex h-20 w-full items-end rounded bg-slate-900 px-1.5">
                  <div
                    className="w-full rounded-t bg-sky-600"
                    style={{ height: `${Math.max(12, Math.round((m.count / maxMonthCount) * 100))}%` }}
                  />
                </div>
                <span className="font-mono text-[10px] text-slate-400">{m.month}</span>
              </div>
            ))}
          </div>
        </section>
      )}

      <section className="space-y-3 rounded-lg border border-slate-700 bg-slate-800 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-base font-semibold text-white">
              Discover AI: Spatio-Temporal Hotspots, Trend Spikes &amp; Human Review Gate
            </h3>
            <p className="text-xs text-slate-400">
              Gate 3: Validate findings to promote into Case Board inquiries, or dismiss false positives.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex rounded border border-slate-700 bg-slate-900 p-0.5 text-xs">
              {STATUS_FILTERS.map((st) => (
                <button
                  key={st}
                  type="button"
                  onClick={() => {
                    setLoadingPatterns(true)
                    setStatusFilter(st)
                  }}
                  className={`rounded px-2 py-0.5 capitalize ${
                    statusFilter === st ? 'bg-sky-700 text-white' : 'text-slate-400 hover:text-white'
                  }`}
                >
                  {st}
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={refreshPatterns}
              className="rounded border border-slate-600 px-3 py-1 text-xs text-slate-200 hover:bg-slate-700"
            >
              Re-scan Patterns
            </button>
          </div>
        </div>

        {loadingPatterns ? (
          <Notice tone="loading" title="Scanning spatio-temporal patterns & trend spikes…" />
        ) : patterns.length === 0 ? (
          <Notice tone="empty" title="No patterns in this filter">
            Upload or add incidents, or click Re-scan Patterns to evaluate clusters and emerging spikes.
          </Notice>
        ) : (
          <div className="grid gap-3 md:grid-cols-2">
            {patterns.map((p, idx) => (
              <article key={p.id ?? idx} className="flex flex-col justify-between rounded border border-slate-700 bg-slate-900 p-3">
                <div>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs uppercase tracking-wide text-sky-400">
                      {p.pattern_type.replace(/_/g, ' ')}
                    </span>
                    <div className="flex items-center gap-1.5">
                      <span
                        className={`rounded px-1.5 py-0.5 font-mono text-[10px] uppercase ${
                          p.status === 'validated'
                            ? 'bg-emerald-900/60 text-emerald-200'
                            : p.status === 'dismissed'
                              ? 'bg-slate-700 text-slate-300'
                              : 'bg-amber-900/60 text-amber-200'
                        }`}
                      >
                        {p.status ?? 'unreviewed'}
                      </span>
                      <span className="rounded bg-slate-800 px-2 py-0.5 text-xs text-amber-300">
                        {Math.round(p.confidence * 100)}% confidence
                      </span>
                    </div>
                  </div>
                  <p className="mt-1 font-medium text-white">{p.title}</p>
                  <p className="mt-1 text-xs text-slate-400">{p.description}</p>
                </div>

                <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-slate-800 pt-2">
                  {p.entity_ids?.[0] && (
                    <Link
                      to={`/?center=${p.entity_ids[0]}`}
                      className="rounded border border-slate-600 px-2 py-0.5 text-xs text-sky-300 hover:bg-slate-800"
                    >
                      Focus on Workspace
                    </Link>
                  )}
                  {p.id && p.status !== 'validated' && (
                    <button
                      type="button"
                      disabled={busyPatternId === p.id}
                      onClick={() => reviewPattern(p.id, 'validate')}
                      className="ml-auto rounded bg-emerald-700 px-2.5 py-0.5 text-xs font-medium text-white hover:bg-emerald-600 disabled:opacity-50"
                    >
                      Validate &amp; Promote
                    </button>
                  )}
                  {p.id && p.status !== 'dismissed' && (
                    <button
                      type="button"
                      disabled={busyPatternId === p.id}
                      onClick={() => reviewPattern(p.id, 'dismiss')}
                      className="rounded border border-slate-600 px-2.5 py-0.5 text-xs text-slate-300 hover:bg-slate-800 disabled:opacity-50"
                    >
                      Dismiss
                    </button>
                  )}
                </div>
              </article>
            ))}
          </div>
        )}
      </section>
    </div>
  )
}

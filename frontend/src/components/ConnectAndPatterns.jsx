import { useEffect, useState } from 'react'

import client from '../api/client'
import Notice, { ErrorStrip } from './Notice'

export default function ConnectAndPatterns() {
  const [idA, setIdA] = useState('')
  const [idB, setIdB] = useState('')
  const [connResult, setConnResult] = useState(null)
  const [busyConn, setBusyConn] = useState(false)

  const [patterns, setPatterns] = useState([])
  const [loadingPatterns, setLoadingPatterns] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    client
      .get('/patterns')
      .then((r) => setPatterns(r.data))
      .catch(() => setPatterns([]))
      .finally(() => setLoadingPatterns(false))
  }, [])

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

  const refreshPatterns = () => {
    setLoadingPatterns(true)
    client
      .post('/patterns/run')
      .then((r) => setPatterns(r.data))
      .catch(() => setError('Pattern detection failed.'))
      .finally(() => setLoadingPatterns(false))
  }

  return (
    <div className="space-y-6">
      {error && <ErrorStrip>{error}</ErrorStrip>}

      <section className="space-y-3 rounded-lg border border-slate-700 bg-slate-800 p-4">
        <h3 className="text-base font-semibold text-white">
          Connect the Dots: Two-Incident / Person Link Probability &amp; Common Links
        </h3>
        <form onSubmit={checkConnection} className="flex flex-wrap gap-2">
          <input
            type="number"
            value={idA}
            onChange={(e) => setIdA(e.target.value)}
            placeholder="Entity / Incident ID A"
            className="w-48 rounded border border-slate-600 bg-slate-900 px-3 py-1.5 text-sm text-white placeholder:text-slate-500"
          />
          <input
            type="number"
            value={idB}
            onChange={(e) => setIdB(e.target.value)}
            placeholder="Entity / Incident ID B"
            className="w-48 rounded border border-slate-600 bg-slate-900 px-3 py-1.5 text-sm text-white placeholder:text-slate-500"
          />
          <button
            type="submit"
            disabled={busyConn || !idA.trim() || !idB.trim()}
            className="rounded bg-sky-700 px-4 py-1.5 text-sm font-medium text-white hover:bg-sky-600 disabled:opacity-50"
          >
            {busyConn ? 'Computing…' : 'Calculate Probability & Common Links'}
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
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-base font-semibold text-white">
            Incident &amp; Accident Pattern Recognition
          </h3>
          <button
            type="button"
            onClick={refreshPatterns}
            className="rounded border border-slate-600 px-3 py-1 text-xs text-slate-200 hover:bg-slate-700"
          >
            Re-scan Patterns
          </button>
        </div>

        {loadingPatterns ? (
          <Notice tone="loading" title="Scanning incident patterns…" />
        ) : patterns.length === 0 ? (
          <Notice tone="empty" title="No patterns detected yet">
            Upload or add multiple incidents to surface spatial hotspots and recurring signatures.
          </Notice>
        ) : (
          <div className="grid gap-3 md:grid-cols-2">
            {patterns.map((p, idx) => (
              <article key={idx} className="rounded border border-slate-700 bg-slate-900 p-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs uppercase tracking-wide text-sky-400">
                    {p.pattern_type.replace(/_/g, ' ')}
                  </span>
                  <span className="rounded bg-slate-800 px-2 py-0.5 text-xs text-amber-300">
                    {Math.round(p.confidence * 100)}% confidence
                  </span>
                </div>
                <p className="mt-1 font-medium text-white">{p.title}</p>
                <p className="mt-1 text-xs text-slate-400">{p.description}</p>
              </article>
            ))}
          </div>
        )}
      </section>
    </div>
  )
}

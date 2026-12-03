import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'

import client from '../api/client'
import GraphView from '../components/GraphView'
import IncidentMap from '../components/IncidentMap'
import Notice, { ErrorStrip } from '../components/Notice'

export default function Cases() {
  const [cases, setCases] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [selectedCaseId, setSelectedCaseId] = useState(null)
  const [detail, setDetail] = useState(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [search, setSearch] = useState('')

  useEffect(() => {
    let cancelled = false
    client
      .get('/cases')
      .then((r) => {
        if (cancelled) return
        setCases(r.data)
        if (r.data.length > 0 && selectedCaseId == null) {
          setSelectedCaseId(r.data[0].id)
        }
      })
      .catch(() => !cancelled && setError('Could not load cases.'))
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    if (selectedCaseId == null) return
    let cancelled = false
    setDetailLoading(true)
    client
      .get(`/cases/${selectedCaseId}`)
      .then((r) => !cancelled && setDetail(r.data))
      .catch(() => !cancelled && setDetail(null))
      .finally(() => !cancelled && setDetailLoading(false))
    return () => {
      cancelled = true
    }
  }, [selectedCaseId])

  const filtered = cases.filter((c) => {
    const q = search.trim().toLowerCase()
    if (!q) return true
    return (
      c.name.toLowerCase().includes(q) ||
      (c.source_ref ?? '').toLowerCase().includes(q) ||
      (c.attributes?.crime_type ?? '').toLowerCase().includes(q)
    )
  })

  const mapPoints = (detail?.graph?.nodes ?? [])
    .map((n) => n.data)
    .filter((d) => d.latitude != null && d.longitude != null)
    .map((d) => ({
      id: Number(d.id),
      name: d.label,
      entity_type: d.entity_type,
      agency_code: d.agency_code,
      latitude: d.latitude,
      longitude: d.longitude,
      attributes: d.attributes,
    }))

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold text-white">Case Explorer</h2>
          <p className="mt-1 text-sm text-slate-400">
            Isolate any single case to inspect its linked network, map locations, and attached files.
          </p>
        </div>
        {selectedCaseId != null && (
          <Link
            to={`/ingest?case_id=${selectedCaseId}`}
            className="rounded bg-sky-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-sky-600"
          >
            + Attach missing file to this case
          </Link>
        )}
      </header>

      {error && <ErrorStrip>{error}</ErrorStrip>}

      {loading ? (
        <Notice tone="loading" title="Loading cases…" />
      ) : (
        <div className="grid gap-5 lg:grid-cols-[320px_1fr]">
          <aside className="space-y-3 rounded-lg border border-slate-700 bg-slate-800 p-3">
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Filter cases by name or FIR…"
              className="w-full rounded border border-slate-600 bg-slate-900 px-3 py-1.5 text-sm text-white placeholder:text-slate-500 focus:border-sky-600 focus:outline-none"
            />
            <ul className="max-h-[38rem] space-y-1.5 overflow-y-auto pr-1">
              {filtered.map((c) => {
                const active = c.id === selectedCaseId
                return (
                  <li key={c.id}>
                    <button
                      type="button"
                      onClick={() => setSelectedCaseId(c.id)}
                      className={`w-full rounded border px-3 py-2 text-left text-sm transition ${
                        active
                          ? 'border-sky-500 bg-slate-900 text-white'
                          : 'border-slate-700 bg-slate-900/50 text-slate-300 hover:border-slate-500'
                      }`}
                    >
                      <p className="font-medium">{c.name}</p>
                      <p className="mt-0.5 text-xs text-slate-400">
                        {c.source_ref ?? 'No ref'} · {c.linked_count} links · {c.file_count} files
                      </p>
                    </button>
                  </li>
                )
              })}
              {filtered.length === 0 && (
                <li className="py-4 text-center text-xs text-slate-500">No matching cases.</li>
              )}
            </ul>
          </aside>

          <section className="space-y-4">
            {detailLoading && <Notice tone="loading" title="Isolating case network…" />}
            {!detailLoading && detail && (
              <>
                <div className="rounded-lg border border-slate-700 bg-slate-800 p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h3 className="text-lg font-semibold text-white">{detail.case.name}</h3>
                      <p className="text-xs text-slate-400">
                        {detail.case.agency_code} · {detail.case.source_ref ?? 'No source ref'} ·{' '}
                        {detail.case.attributes?.crime_type ?? 'incident'} ·{' '}
                        {detail.case.attributes?.status ?? 'active'}
                      </p>
                    </div>
                    <span className="rounded bg-slate-700 px-2 py-0.5 text-xs text-slate-200">
                      {detail.graph.nodes.length} nodes · {detail.graph.edges.length} links
                    </span>
                  </div>
                </div>

                <div className="grid gap-4 xl:grid-cols-2">
                  <div className="rounded-lg border border-slate-700 bg-slate-800 p-3">
                    <h4 className="mb-2 text-sm font-medium text-slate-300">Isolated Case Graph</h4>
                    <GraphView
                      elements={detail.graph}
                      centerId={detail.case.id}
                      onSelect={() => {}}
                      onRecentre={() => {}}
                    />
                  </div>
                  <div className="rounded-lg border border-slate-700 bg-slate-800 p-3">
                    <h4 className="mb-2 text-sm font-medium text-slate-300">Case Locations</h4>
                    <IncidentMap points={mapPoints} selectedId={detail.case.id} />
                  </div>
                </div>

                <div className="rounded-lg border border-slate-700 bg-slate-800 p-4">
                  <h4 className="text-sm font-medium text-white">
                    Attached Case Files ({detail.files.length})
                  </h4>
                  {detail.files.length === 0 ? (
                    <p className="mt-2 text-xs text-slate-400">
                      No files attached yet. Use &ldquo;Attach missing file to this case&rdquo; to upload reports or evidence.
                    </p>
                  ) : (
                    <ul className="mt-2 divide-y divide-slate-700 text-sm">
                      {detail.files.map((f) => (
                        <li key={f.id} className="flex items-center justify-between py-2">
                          <span className="text-slate-200">{f.filename}</span>
                          <span className="text-xs text-slate-400">
                            {f.file_type} · {new Date(f.created_at).toLocaleString()}
                          </span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </>
            )}
          </section>
        </div>
      )}
    </div>
  )
}

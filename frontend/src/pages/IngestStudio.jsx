import { useCallback, useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'

import client from '../api/client'
import Notice, { ErrorStrip } from '../components/Notice'

const FLAG_TONES = {
  high: 'border-red-700 bg-red-950/60 text-red-200',
  medium: 'border-amber-700 bg-amber-950/60 text-amber-200',
  info: 'border-sky-700 bg-sky-950/50 text-sky-200',
}

export default function IngestStudio() {
  const [searchParams] = useSearchParams()
  const initialCaseId = searchParams.get('case_id') ?? ''

  const [file, setFile] = useState(null)
  const [targetCaseId, setTargetCaseId] = useState(initialCaseId)
  const [uploading, setUploading] = useState(false)
  const [jobs, setJobs] = useState([])
  const [loadingJobs, setLoadingJobs] = useState(true)
  const [busyId, setBusyId] = useState(null)
  const [error, setError] = useState('')
  const [statusMsg, setStatusMsg] = useState('')

  // Single-record quick entry state
  const [singleName, setSingleName] = useState('')
  const [singleType, setSingleType] = useState('person')
  const [singleRef, setSingleRef] = useState('')
  const [singleLat, setSingleLat] = useState('')
  const [singleLng, setSingleLng] = useState('')

  const loadJobs = useCallback(() => {
    setLoadingJobs(true)
    client
      .get('/ingest/jobs')
      .then((r) => setJobs(r.data))
      .catch(() => setError('Could not load staged ingestion jobs.'))
      .finally(() => setLoadingJobs(false))
  }, [])

  useEffect(() => {
    loadJobs()
  }, [loadJobs])

  const handleStageUpload = (e) => {
    e.preventDefault()
    if (!file) return
    setUploading(true)
    setError('')
    setStatusMsg('')
    const form = new FormData()
    form.append('file', file)
    if (targetCaseId.trim()) {
      form.append('target_case_id', targetCaseId.trim())
    }
    client
      .post('/ingest/stage', form, { headers: { 'Content-Type': 'multipart/form-data' } })
      .then((r) => {
        setJobs((prev) => [r.data, ...prev])
        setFile(null)
        setStatusMsg(`Staged "${r.data.filename}" for human review — nothing committed to DB yet.`)
      })
      .catch((err) => setError(err.response?.data?.detail ?? 'Upload staging failed.'))
      .finally(() => setUploading(false))
  }

  const handleDecision = (jobId, action) => {
    setBusyId(jobId)
    setError('')
    setStatusMsg('')
    client
      .post(`/ingest/${jobId}/${action}`)
      .then((r) => {
        setJobs((prev) => prev.map((j) => (j.id === jobId ? r.data : j)))
        setStatusMsg(
          action === 'approve'
            ? `Job #${jobId} approved and committed to PostgreSQL.`
            : `Job #${jobId} rejected and discarded.`,
        )
      })
      .catch((err) => setError(err.response?.data?.detail ?? `Could not ${action} job.`))
      .finally(() => setBusyId(null))
  }

  const handleSingleCreate = (e) => {
    e.preventDefault()
    if (!singleName.trim()) return
    setError('')
    setStatusMsg('')
    client
      .post('/entities', {
        entity_type: singleType,
        name: singleName.trim(),
        source_ref: singleRef.trim() || null,
        is_shared: true,
        latitude: singleLat ? Number(singleLat) : null,
        longitude: singleLng ? Number(singleLng) : null,
      })
      .then((r) => {
        setSingleName('')
        setSingleRef('')
        setSingleLat('')
        setSingleLng('')
        setStatusMsg(`Added ${r.data.entity_type} "${r.data.name}" (id ${r.data.id}) live to DB.`)
      })
      .catch((err) => setError(err.response?.data?.detail ?? 'Could not create record.'))
  }

  return (
    <div className="space-y-6">
      <header>
        <h2 className="text-xl font-semibold text-white">Universal Data Upload &amp; AI Verification</h2>
        <p className="mt-1 text-sm text-slate-400">
          Upload any format (PDF, TXT, CSV, XLSX, JSON, or missing case files). AI extracts entities,
          checks authenticity, and flags common links—requiring your approval before committing to the DB.
        </p>
      </header>

      {error && <ErrorStrip>{error}</ErrorStrip>}
      {statusMsg && (
        <div className="rounded border border-emerald-700 bg-emerald-950/60 px-4 py-2.5 text-sm text-emerald-200">
          {statusMsg}
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-2">
        <form
          onSubmit={handleStageUpload}
          className="space-y-3 rounded-lg border border-slate-700 bg-slate-800 p-4"
        >
          <h3 className="text-sm font-semibold uppercase tracking-wide text-slate-300">
            1. Upload Any-Format File (Staged for AI Check)
          </h3>
          <input
            type="file"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className="block w-full text-sm text-slate-300 file:mr-3 file:rounded file:border-0 file:bg-sky-700 file:px-3 file:py-1.5 file:text-sm file:font-medium file:text-white hover:file:bg-sky-600"
          />
          <div>
            <label className="block text-xs text-slate-400">
              Attach to Existing Case ID (optional — for missing case files)
            </label>
            <input
              value={targetCaseId}
              onChange={(e) => setTargetCaseId(e.target.value)}
              placeholder="e.g. 412"
              className="mt-1 w-full rounded border border-slate-600 bg-slate-900 px-3 py-1.5 text-sm text-white placeholder:text-slate-500"
            />
          </div>
          <button
            type="submit"
            disabled={!file || uploading}
            className="rounded bg-sky-700 px-4 py-2 text-sm font-medium text-white hover:bg-sky-600 disabled:opacity-50"
          >
            {uploading ? 'Analyzing & Staging…' : 'Analyze & Stage for Approval'}
          </button>
        </form>

        <form
          onSubmit={handleSingleCreate}
          className="space-y-3 rounded-lg border border-slate-700 bg-slate-800 p-4"
        >
          <h3 className="text-sm font-semibold uppercase tracking-wide text-slate-300">
            2. Quick Single-Record Entry (Admin)
          </h3>
          <div className="grid grid-cols-2 gap-2">
            <select
              value={singleType}
              onChange={(e) => setSingleType(e.target.value)}
              className="rounded border border-slate-600 bg-slate-900 px-3 py-1.5 text-sm text-white"
            >
              <option value="person">Person</option>
              <option value="crime_event">Case / Incident</option>
              <option value="phone">Phone</option>
              <option value="vehicle">Vehicle</option>
              <option value="location">Location</option>
              <option value="organization">Organization</option>
            </select>
            <input
              value={singleRef}
              onChange={(e) => setSingleRef(e.target.value)}
              placeholder="Source / FIR ref"
              className="rounded border border-slate-600 bg-slate-900 px-3 py-1.5 text-sm text-white placeholder:text-slate-500"
            />
          </div>
          <input
            value={singleName}
            onChange={(e) => setSingleName(e.target.value)}
            placeholder="Name / Title / Plate / Phone"
            className="w-full rounded border border-slate-600 bg-slate-900 px-3 py-1.5 text-sm text-white placeholder:text-slate-500"
          />
          <div className="grid grid-cols-2 gap-2">
            <input
              value={singleLat}
              onChange={(e) => setSingleLat(e.target.value)}
              placeholder="Latitude (optional)"
              className="rounded border border-slate-600 bg-slate-900 px-3 py-1.5 text-sm text-white placeholder:text-slate-500"
            />
            <input
              value={singleLng}
              onChange={(e) => setSingleLng(e.target.value)}
              placeholder="Longitude (optional)"
              className="rounded border border-slate-600 bg-slate-900 px-3 py-1.5 text-sm text-white placeholder:text-slate-500"
            />
          </div>
          <button
            type="submit"
            disabled={!singleName.trim()}
            className="rounded border border-slate-600 px-4 py-1.5 text-sm text-slate-200 hover:bg-slate-700 disabled:opacity-50"
          >
            Add Record Live
          </button>
        </form>
      </div>

      <section className="space-y-3">
        <h3 className="text-lg font-semibold text-white">
          AI Extraction &amp; Authenticity Review Queue ({jobs.length})
        </h3>
        {loadingJobs ? (
          <Notice tone="loading" title="Loading ingestion queue…" />
        ) : jobs.length === 0 ? (
          <Notice tone="empty" title="No staged uploads">
            Upload a file above to see AI classification, authenticity score, flags, and common links.
          </Notice>
        ) : (
          jobs.map((job) => {
            const pct = Math.round((job.authenticity_score ?? 0) * 100)
            const pending = job.status === 'pending_approval'
            const entities = job.staged_payload?.entities ?? []
            const rels = job.staged_payload?.relationships ?? []
            return (
              <article
                key={job.id}
                className="space-y-3 rounded-lg border border-slate-700 bg-slate-800 p-4"
              >
                <header className="flex flex-wrap items-center gap-3">
                  <span className="font-semibold text-white">{job.filename}</span>
                  <span className="rounded bg-slate-700 px-2 py-0.5 text-xs text-slate-200">
                    {job.detected_format.toUpperCase()} · {job.detected_domain.replace(/_/g, ' ')}
                  </span>
                  <span
                    className={`rounded px-2 py-0.5 text-xs font-semibold ${
                      pct >= 80
                        ? 'bg-emerald-900/70 text-emerald-200'
                        : pct >= 55
                          ? 'bg-amber-900/70 text-amber-200'
                          : 'bg-red-900/70 text-red-200'
                    }`}
                  >
                    AI Authenticity: {pct}%
                  </span>
                  <span className="ml-auto rounded bg-slate-900 px-2 py-0.5 text-xs text-slate-300">
                    {job.status.replace(/_/g, ' ')}
                  </span>
                </header>

                {job.flags?.length > 0 && (
                  <ul className="space-y-1.5">
                    {job.flags.map((f, idx) => (
                      <li
                        key={idx}
                        className={`rounded border px-3 py-1.5 text-xs ${FLAG_TONES[f.severity] ?? FLAG_TONES.info}`}
                      >
                        <strong className="uppercase">{f.severity}:</strong> {f.message}
                      </li>
                    ))}
                  </ul>
                )}

                {job.links_found?.length > 0 && (
                  <div className="rounded border border-sky-800 bg-sky-950/30 p-3">
                    <p className="text-xs font-semibold uppercase tracking-wide text-sky-300">
                      Common Links &amp; Case Connections Discovered
                    </p>
                    <ul className="mt-1 space-y-1 text-xs text-slate-200">
                      {job.links_found.map((lk, idx) => (
                        <li key={idx}>• {lk.reason}</li>
                      ))}
                    </ul>
                  </div>
                )}

                <div className="grid gap-3 md:grid-cols-2">
                  <div className="rounded border border-slate-700 bg-slate-900 p-3">
                    <p className="text-xs font-semibold text-slate-400">
                      Extracted Entities ({entities.length})
                    </p>
                    <ul className="mt-1.5 max-h-36 space-y-1 overflow-y-auto text-xs text-slate-200">
                      {entities.slice(0, 20).map((e, i) => (
                        <li key={i}>
                          <span className="text-sky-300">[{e.entity_type}]</span> {e.name}
                        </li>
                      ))}
                    </ul>
                  </div>
                  <div className="rounded border border-slate-700 bg-slate-900 p-3">
                    <p className="text-xs font-semibold text-slate-400">
                      Extracted Relationships ({rels.length})
                    </p>
                    <ul className="mt-1.5 max-h-36 space-y-1 overflow-y-auto text-xs text-slate-200">
                      {rels.slice(0, 20).map((r, i) => (
                        <li key={i}>
                          {r.src_temp_id} — <em>{r.rel_type}</em> → {r.dst_temp_id} ({r.valid_from})
                        </li>
                      ))}
                    </ul>
                  </div>
                </div>

                {pending && (
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      disabled={busyId === job.id}
                      onClick={() => handleDecision(job.id, 'approve')}
                      className="rounded bg-emerald-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-600 disabled:opacity-50"
                    >
                      Approve &amp; Commit to DB
                    </button>
                    <button
                      type="button"
                      disabled={busyId === job.id}
                      onClick={() => handleDecision(job.id, 'reject')}
                      className="rounded border border-slate-600 px-3 py-1.5 text-sm text-slate-300 hover:bg-slate-700 disabled:opacity-50"
                    >
                      Reject
                    </button>
                  </div>
                )}
              </article>
            )
          })
        )}
      </section>
    </div>
  )
}

import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'

import client from '../api/client'
import DetectiveCasePanel from '../components/DetectiveCasePanel'
import GraphView from '../components/GraphView'
import IncidentMap from '../components/IncidentMap'
import Notice, { ErrorStrip } from '../components/Notice'
import { useAuth } from '../context/AuthContext'

const STAGES = [
  { key: 'intake', label: 'Intake' },
  { key: 'triage', label: 'Triage' },
  { key: 'investigation', label: 'Investigation' },
  { key: 'review', label: 'Review' },
  { key: 'closed', label: 'Closed' },
]

const PRIORITY_STYLE = {
  low: 'bg-slate-700 text-slate-300',
  medium: 'bg-sky-900/70 text-sky-200',
  high: 'bg-amber-900/70 text-amber-200',
  critical: 'bg-red-900/70 text-red-200',
}

export default function Cases() {
  const { user } = useAuth()
  const [cases, setCases] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [statusMsg, setStatusMsg] = useState('')

  const [view, setView] = useState('board')
  const [selectedCaseId, setSelectedCaseId] = useState(null)
  const [detailState, setDetailState] = useState({ id: null, data: null, error: '' })
  const [search, setSearch] = useState('')
  const [tab, setTab] = useState('network')
  const [reloads, setReloads] = useState(0)

  // New Case Intake modal
  const [intakeOpen, setIntakeOpen] = useState(false)
  const [newTitle, setNewTitle] = useState('')
  const [newType, setNewType] = useState('incident')
  const [newRef, setNewRef] = useState('')
  const [newCity, setNewCity] = useState('Ahmedabad')
  const [newPriority, setNewPriority] = useState('medium')
  const [newSummary, setNewSummary] = useState('')
  const [newShared, setNewShared] = useState(false)

  // Workspace inputs
  const [taskTitle, setTaskTitle] = useState('')
  const [noteText, setNoteText] = useState('')
  const [closureNotes, setClosureNotes] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let cancelled = false
    client
      .get('/cases')
      .then((r) => {
        if (cancelled) return
        setCases(r.data)
        setSelectedCaseId((prev) => prev ?? (r.data[0]?.id ?? null))
      })
      .catch(() => !cancelled && setError('Could not load cases.'))
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
  }, [reloads])

  useEffect(() => {
    if (selectedCaseId == null) return undefined
    let cancelled = false
    client
      .get(`/cases/${selectedCaseId}`)
      .then((r) => {
        if (cancelled) return
        setDetailState({ id: selectedCaseId, data: r.data, error: '' })
        setClosureNotes(r.data.workflow?.closure_notes ?? '')
      })
      .catch(() => !cancelled && setDetailState({ id: selectedCaseId, data: null, error: 'Could not load case details.' }))
    return () => {
      cancelled = true
    }
  }, [selectedCaseId, reloads])

  useEffect(() => {
    const source = new EventSource('/api/events/stream')
    // Coalesce bursts (see Dashboard.jsx): one refresh after events settle.
    let timer = null
    source.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data)
        if (msg?.type && msg.type !== 'connected') {
          clearTimeout(timer)
          timer = setTimeout(() => setReloads((n) => n + 1), 1500)
        }
      } catch {
        // ignore keepalives
      }
    }
    return () => {
      clearTimeout(timer)
      source.close()
    }
  }, [])

  const detail = detailState.id === selectedCaseId ? detailState.data : null
  const detailLoading = selectedCaseId != null && detailState.id !== selectedCaseId && !detailState.error

  const filtered = cases.filter((c) => {
    const q = search.trim().toLowerCase()
    if (!q) return true
    return (
      c.name.toLowerCase().includes(q) ||
      (c.source_ref ?? '').toLowerCase().includes(q) ||
      (c.attributes?.crime_type ?? '').toLowerCase().includes(q)
    )
  })

  const openCase = useCallback((id) => {
    setSelectedCaseId(id)
    setView('workspace')
    setStatusMsg('')
    setError('')
  }, [])

  const handleCreateCase = (e) => {
    e.preventDefault()
    if (!newTitle.trim()) return
    setBusy(true)
    setError('')
    client
      .post('/cases', {
        title: newTitle.trim(),
        crime_type: newType.trim() || 'incident',
        source_ref: newRef.trim() || null,
        city: newCity.trim() || null,
        priority: newPriority,
        summary: newSummary.trim(),
        is_shared: newShared,
      })
      .then((r) => {
        setIntakeOpen(false)
        setNewTitle('')
        setNewRef('')
        setNewSummary('')
        setSelectedCaseId(r.data.id)
        setView('workspace')
        setStatusMsg(`Opened case "${r.data.name}" in Intake stage.`)
        setReloads((n) => n + 1)
      })
      .catch((err) => setError(err.response?.data?.detail ?? 'Could not open case.'))
      .finally(() => setBusy(false))
  }

  const updateWorkflow = (patch, extraMsg) => {
    if (!selectedCaseId) return
    setBusy(true)
    setError('')
    setStatusMsg('')
    client
      .patch(`/cases/${selectedCaseId}/stage`, patch)
      .then(() => {
        setStatusMsg(extraMsg ?? 'Case workflow updated.')
        setReloads((n) => n + 1)
      })
      .catch((err) => setError(err.response?.data?.detail ?? 'Workflow update failed.'))
      .finally(() => setBusy(false))
  }

  const addTask = (e) => {
    e.preventDefault()
    if (!taskTitle.trim() || !selectedCaseId) return
    setBusy(true)
    client
      .post(`/cases/${selectedCaseId}/tasks`, { title: taskTitle.trim(), status: 'open', source: 'human' })
      .then(() => {
        setTaskTitle('')
        setReloads((n) => n + 1)
      })
      .catch((err) => setError(err.response?.data?.detail ?? 'Could not add task.'))
      .finally(() => setBusy(false))
  }

  const setTaskStatus = (taskId, nextStatus) => {
    if (!selectedCaseId) return
    setBusy(true)
    client
      .patch(`/cases/${selectedCaseId}/tasks/${taskId}`, { status: nextStatus })
      .then(() => setReloads((n) => n + 1))
      .catch((err) => setError(err.response?.data?.detail ?? 'Could not update task.'))
      .finally(() => setBusy(false))
  }

  const addNote = (e) => {
    e.preventDefault()
    if (!noteText.trim() || !selectedCaseId) return
    setBusy(true)
    client
      .post(`/cases/${selectedCaseId}/notes`, { content: noteText.trim(), note_type: 'field_note' })
      .then(() => {
        setNoteText('')
        setReloads((n) => n + 1)
      })
      .catch((err) => setError(err.response?.data?.detail ?? 'Could not save note.'))
      .finally(() => setBusy(false))
  }

  const exportDossier = () => {
    if (!selectedCaseId) return
    client.get(`/cases/${selectedCaseId}/dossier`).then((r) => {
      const blob = new Blob([JSON.stringify(r.data, null, 2)], { type: 'application/json' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `nexus-case-${selectedCaseId}-dossier.json`
      a.click()
      URL.revokeObjectURL(url)
    })
  }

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

  const proposedTasks = (detail?.tasks ?? []).filter((t) => t.status === 'proposed')
  const activeTasks = (detail?.tasks ?? []).filter((t) => t.status !== 'proposed')

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold text-white">Case Board</h2>
          <p className="mt-1 text-sm text-slate-400">
            Manage investigations from intake to supervisor-signed closure while isolating case networks, evidence, and tasks.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filter cases…"
            className="rounded border border-slate-600 bg-slate-900 px-3 py-1.5 text-sm text-white placeholder:text-slate-500"
          />
          <div className="flex rounded border border-slate-700 bg-slate-900 p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setView('board')}
              className={`rounded px-2.5 py-1 ${view === 'board' ? 'bg-sky-700 text-white' : 'text-slate-300'}`}
            >
              Kanban Board
            </button>
            <button
              type="button"
              onClick={() => setView('workspace')}
              className={`rounded px-2.5 py-1 ${view === 'workspace' ? 'bg-sky-700 text-white' : 'text-slate-300'}`}
            >
              Case Workspace
            </button>
          </div>
          <button
            type="button"
            onClick={() => setIntakeOpen((v) => !v)}
            className="rounded bg-emerald-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-600"
          >
            + New Case Intake
          </button>
        </div>
      </header>

      {error && <ErrorStrip>{error}</ErrorStrip>}
      {statusMsg && (
        <div className="rounded border border-emerald-700 bg-emerald-950/60 px-4 py-2 text-sm text-emerald-200">
          {statusMsg}
        </div>
      )}

      {intakeOpen && (
        <form onSubmit={handleCreateCase} className="space-y-3 rounded-lg border border-sky-700/60 bg-slate-800 p-4">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold uppercase tracking-wide text-sky-300">
              New Case Intake Form
            </h3>
            <button type="button" onClick={() => setIntakeOpen(false)} className="text-xs text-slate-400 hover:text-white">
              Cancel
            </button>
          </div>
          <div className="grid gap-3 md:grid-cols-3">
            <input
              required
              value={newTitle}
              onChange={(e) => setNewTitle(e.target.value)}
              placeholder="Case title (e.g. FIR/2026/0991 — Port Fraud)"
              className="rounded border border-slate-600 bg-slate-900 px-3 py-1.5 text-sm text-white md:col-span-2"
            />
            <input
              value={newRef}
              onChange={(e) => setNewRef(e.target.value)}
              placeholder="FIR / Case Reference"
              className="rounded border border-slate-600 bg-slate-900 px-3 py-1.5 text-sm text-white"
            />
            <input
              value={newType}
              onChange={(e) => setNewType(e.target.value)}
              placeholder="Incident type (e.g. financial_fraud)"
              className="rounded border border-slate-600 bg-slate-900 px-3 py-1.5 text-sm text-white"
            />
            <input
              value={newCity}
              onChange={(e) => setNewCity(e.target.value)}
              placeholder="City (e.g. Ahmedabad)"
              className="rounded border border-slate-600 bg-slate-900 px-3 py-1.5 text-sm text-white"
            />
            <select
              value={newPriority}
              onChange={(e) => setNewPriority(e.target.value)}
              className="rounded border border-slate-600 bg-slate-900 px-3 py-1.5 text-sm text-white"
            >
              <option value="low">Priority: Low</option>
              <option value="medium">Priority: Medium</option>
              <option value="high">Priority: High</option>
              <option value="critical">Priority: Critical</option>
            </select>
          </div>
          <textarea
            rows={2}
            value={newSummary}
            onChange={(e) => setNewSummary(e.target.value)}
            placeholder="Initial intake summary / complaint overview…"
            className="w-full rounded border border-slate-600 bg-slate-900 px-3 py-1.5 text-sm text-white"
          />
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label className="flex items-center gap-2 text-xs text-slate-300">
              <input type="checkbox" checked={newShared} onChange={(e) => setNewShared(e.target.checked)} />
              Share case metadata across agencies (<code>is_shared</code>)
            </label>
            <button
              type="submit"
              disabled={busy || !newTitle.trim()}
              className="rounded bg-sky-700 px-4 py-1.5 text-sm font-medium text-white hover:bg-sky-600 disabled:opacity-50"
            >
              Open Case in Intake
            </button>
          </div>
        </form>
      )}

      {loading ? (
        <Notice tone="loading" title="Loading Case Board…" />
      ) : view === 'board' ? (
        <div className="grid gap-3 lg:grid-cols-5">
          {STAGES.map((st) => {
            const colCases = filtered.filter((c) => (c.workflow?.stage ?? 'intake') === st.key)
            return (
              <section key={st.key} className="flex flex-col rounded-lg border border-slate-700 bg-slate-800/70 p-3">
                <header className="mb-2.5 flex items-center justify-between border-b border-slate-700 pb-2">
                  <span className="text-xs font-semibold uppercase tracking-wider text-slate-200">{st.label}</span>
                  <span className="rounded bg-slate-900 px-1.5 py-0.5 font-mono text-[11px] text-slate-400">
                    {colCases.length}
                  </span>
                </header>
                <div className="space-y-2">
                  {colCases.map((c) => (
                    <button
                      key={c.id}
                      type="button"
                      onClick={() => openCase(c.id)}
                      className="w-full rounded border border-slate-700 bg-slate-900 p-2.5 text-left transition hover:border-sky-500"
                    >
                      <div className="flex items-center justify-between gap-1">
                        <span className={`rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase ${PRIORITY_STYLE[c.workflow?.priority ?? 'medium']}`}>
                          {c.workflow?.priority ?? 'medium'}
                        </span>
                        <span className="font-mono text-[10px] text-slate-400">{c.agency_code}</span>
                      </div>
                      <p className="mt-1.5 text-xs font-medium text-white">{c.name}</p>
                      <p className="mt-1 text-[11px] text-slate-400">
                        {c.linked_count} links · {c.file_count} files · {c.open_task_count} open
                      </p>
                      {c.proposed_task_count > 0 && (
                        <p className="mt-1 rounded bg-amber-950/60 px-1.5 py-0.5 text-[10px] text-amber-300">
                          {c.proposed_task_count} AI lead(s) awaiting approval
                        </p>
                      )}
                    </button>
                  ))}
                  {colCases.length === 0 && (
                    <p className="py-6 text-center text-xs text-slate-500">No cases in {st.label}</p>
                  )}
                </div>
              </section>
            )
          })}
        </div>
      ) : (
        <div className="grid gap-5 lg:grid-cols-[300px_1fr]">
          <aside className="space-y-2 rounded-lg border border-slate-700 bg-slate-800 p-3">
            <ul className="max-h-[42rem] space-y-1.5 overflow-y-auto pr-1">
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
                        [{(c.workflow?.stage ?? 'intake').toUpperCase()}] · {c.linked_count} links · {c.file_count} files
                      </p>
                    </button>
                  </li>
                )
              })}
            </ul>
          </aside>

          <section className="space-y-4">
            {detailLoading && <Notice tone="loading" title="Isolating case workspace…" />}
            {!detailLoading && detail && (
              <>
                <div className="rounded-lg border border-slate-700 bg-slate-800 p-4">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="rounded bg-sky-900 px-2 py-0.5 font-mono text-xs uppercase text-sky-200">
                          {detail.workflow.stage}
                        </span>
                        <span className={`rounded px-2 py-0.5 text-xs font-semibold uppercase ${PRIORITY_STYLE[detail.workflow.priority]}`}>
                          {detail.workflow.priority}
                        </span>
                        <span className="text-xs text-slate-400">
                          {detail.case.agency_code} · {detail.case.source_ref ?? `Case #${detail.case.id}`}
                        </span>
                      </div>
                      <h3 className="mt-1.5 text-lg font-semibold text-white">{detail.case.name}</h3>
                    </div>

                    <div className="flex flex-wrap gap-2">
                      <Link
                        to={`/ingest?case_id=${detail.case.id}`}
                        className="rounded bg-sky-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-600"
                      >
                        + Attach Evidence File
                      </Link>
                      <button
                        type="button"
                        onClick={exportDossier}
                        className="rounded border border-slate-600 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-700"
                      >
                        Export Dossier JSON
                      </button>
                    </div>
                  </div>

                  <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-slate-700 pt-3 text-xs">
                    <span className="text-slate-400">Stage:</span>
                    {STAGES.map((st) => (
                      <button
                        key={st.key}
                        type="button"
                        disabled={busy || detail.workflow.stage === st.key}
                        onClick={() => {
                          if (st.key === 'closed') {
                            updateWorkflow(
                              { stage: 'closed', closure_notes: closureNotes, force_close: true },
                              'Case signed off and closed by supervisor.',
                            )
                          } else {
                            updateWorkflow({ stage: st.key }, `Moved case to ${st.label}.`)
                          }
                        }}
                        className={`rounded px-2 py-1 ${
                          detail.workflow.stage === st.key
                            ? 'bg-sky-700 font-semibold text-white'
                            : 'border border-slate-600 text-slate-300 hover:bg-slate-700 disabled:opacity-40'
                        }`}
                      >
                        {st.label}
                      </button>
                    ))}

                    <select
                      value={detail.workflow.assigned_to ?? ''}
                      onChange={(e) =>
                        e.target.value && updateWorkflow({ assigned_to: Number(e.target.value) }, 'Updated assignee.')
                      }
                      className="ml-auto rounded border border-slate-600 bg-slate-900 px-2 py-1 text-xs text-white"
                    >
                      <option value="">Unassigned</option>
                      {detail.assignees.map((u) => (
                        <option key={u.id} value={u.id}>
                          Lead: {u.username} ({u.role})
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="flex flex-wrap gap-1 border-b border-slate-700 pb-2 text-xs">
                  {[
                    ['network', `Network & Map (${detail.graph.nodes.length})`],
                    ['detective', 'Detective AI Copilot'],
                    ['tasks', `Tasks & Proposed Leads (${detail.tasks.length})`],
                    ['files', `Evidence Files (${detail.files.length})`],
                    ['notes', `Case Diary & Closure (${detail.notes.length})`],
                  ].map(([key, label]) => (
                    <button
                      key={key}
                      type="button"
                      onClick={() => setTab(key)}
                      className={`rounded px-3 py-1.5 font-medium ${
                        tab === key ? 'bg-slate-700 text-white' : 'text-slate-400 hover:text-white'
                      }`}
                    >
                      {label}
                    </button>
                  ))}
                </div>

                {tab === 'network' && (
                  <div className="grid gap-4 xl:grid-cols-2">
                    <div className="rounded-lg border border-slate-700 bg-slate-800 p-3">
                      <h4 className="mb-2 text-sm font-medium text-slate-300">Isolated Case Graph</h4>
                      <GraphView elements={detail.graph} centerId={detail.case.id} onSelect={() => {}} onRecentre={() => {}} />
                    </div>
                    <div className="rounded-lg border border-slate-700 bg-slate-800 p-3">
                      <h4 className="mb-2 text-sm font-medium text-slate-300">Case Locations</h4>
                      <IncidentMap points={mapPoints} selectedId={detail.case.id} />
                    </div>
                  </div>
                )}

                {tab === 'detective' && (
                  <DetectiveCasePanel
                    key={detail.case.id}
                    caseId={detail.case.id}
                    onTaskChanged={() => setReloads((n) => n + 1)}
                  />
                )}

                {tab === 'tasks' && (
                  <div className="space-y-4">
                    {proposedTasks.length > 0 && (
                      <div className="space-y-2 rounded-lg border border-amber-700/60 bg-amber-950/20 p-4">
                        <h4 className="text-sm font-semibold text-amber-200">
                          Proposed Leads Awaiting Human Approval ({proposedTasks.length})
                        </h4>
                        <ul className="space-y-2">
                          {proposedTasks.map((t) => (
                            <li key={t.id} className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-700 bg-slate-900 p-3 text-sm">
                              <div>
                                <p className="font-medium text-white">{t.title}</p>
                                <p className="text-xs text-slate-400">
                                  Source: {t.source} {t.rationale ? `· ${t.rationale}` : ''}
                                </p>
                              </div>
                              <div className="flex gap-2">
                                <button
                                  type="button"
                                  disabled={busy}
                                  onClick={() => setTaskStatus(t.id, 'open')}
                                  className="rounded bg-emerald-700 px-2.5 py-1 text-xs font-medium text-white hover:bg-emerald-600"
                                >
                                  Accept Lead
                                </button>
                                <button
                                  type="button"
                                  disabled={busy}
                                  onClick={() => setTaskStatus(t.id, 'dismissed')}
                                  className="rounded border border-slate-600 px-2.5 py-1 text-xs text-slate-300 hover:bg-slate-700"
                                >
                                  Dismiss
                                </button>
                              </div>
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}

                    <div className="rounded-lg border border-slate-700 bg-slate-800 p-4">
                      <h4 className="text-sm font-medium text-white">Active Case Tasks ({activeTasks.length})</h4>
                      <form onSubmit={addTask} className="mt-2 flex gap-2">
                        <input
                          value={taskTitle}
                          onChange={(e) => setTaskTitle(e.target.value)}
                          placeholder="Add investigative task…"
                          className="min-w-0 flex-1 rounded border border-slate-600 bg-slate-900 px-3 py-1.5 text-sm text-white"
                        />
                        <button
                          type="submit"
                          disabled={busy || !taskTitle.trim()}
                          className="rounded bg-sky-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-600"
                        >
                          Add Task
                        </button>
                      </form>
                      <ul className="mt-3 space-y-2">
                        {activeTasks.map((t) => (
                          <li key={t.id} className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-700 bg-slate-900 px-3 py-2 text-sm">
                            <div>
                              <span className={t.status === 'completed' ? 'text-slate-400 line-through' : 'text-white'}>
                                {t.title}
                              </span>
                              <span className="ml-2 rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
                                {t.status} · {t.source}
                              </span>
                            </div>
                            {t.status === 'open' && (
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => setTaskStatus(t.id, 'completed')}
                                className="rounded border border-emerald-700 px-2 py-0.5 text-xs text-emerald-300 hover:bg-emerald-900/40"
                              >
                                Mark Done
                              </button>
                            )}
                          </li>
                        ))}
                      </ul>
                    </div>
                  </div>
                )}

                {tab === 'files' && (
                  <div className="rounded-lg border border-slate-700 bg-slate-800 p-4">
                    <h4 className="text-sm font-medium text-white">
                      Attached Case Files &amp; Evidence Digests ({detail.files.length})
                    </h4>
                    {detail.files.length === 0 ? (
                      <p className="mt-2 text-xs text-slate-400">
                        No files attached yet. Use &ldquo;+ Attach Evidence File&rdquo; to upload and verify reports.
                      </p>
                    ) : (
                      <ul className="mt-2 divide-y divide-slate-700 text-sm">
                        {detail.files.map((f) => (
                          <li key={f.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                            <span className="text-slate-200">{f.filename}</span>
                            <span className="font-mono text-xs text-slate-400">
                              {f.file_type}
                              {f.metadata?.file_hash ? ` · sha256:${f.metadata.file_hash.slice(0, 12)}` : ''}
                              {' · '}
                              {new Date(f.created_at).toLocaleString()}
                            </span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}

                {tab === 'notes' && (
                  <div className="grid gap-4 lg:grid-cols-2">
                    <div className="rounded-lg border border-slate-700 bg-slate-800 p-4">
                      <h4 className="text-sm font-medium text-white">Case Diary &amp; Field Notes</h4>
                      <form onSubmit={addNote} className="mt-2 space-y-2">
                        <textarea
                          rows={2}
                          value={noteText}
                          onChange={(e) => setNoteText(e.target.value)}
                          placeholder="Record investigator observation or decision…"
                          className="w-full rounded border border-slate-600 bg-slate-900 px-3 py-1.5 text-sm text-white"
                        />
                        <button
                          type="submit"
                          disabled={busy || !noteText.trim()}
                          className="rounded bg-sky-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-600"
                        >
                          Save Note
                        </button>
                      </form>
                      <ul className="mt-3 space-y-2 text-sm">
                        {detail.notes.map((n) => (
                          <li key={n.id} className="rounded border border-slate-700 bg-slate-900 p-2.5">
                            <p className="text-xs text-slate-400">
                              {n.author_username} · {n.note_type} · {new Date(n.created_at).toLocaleString()}
                            </p>
                            <p className="mt-1 text-slate-200">{n.content}</p>
                          </li>
                        ))}
                      </ul>
                    </div>

                    <div className="rounded-lg border border-slate-700 bg-slate-800 p-4">
                      <h4 className="text-sm font-medium text-white">Supervisor Closure Gate</h4>
                      <p className="mt-1 text-xs text-slate-400">
                        Only an admin/supervisor can sign off final closure. All actions are hash-chained and anchored.
                      </p>
                      <textarea
                        rows={3}
                        value={closureNotes}
                        onChange={(e) => setClosureNotes(e.target.value)}
                        placeholder="Final closure justification & supervisor findings…"
                        className="mt-2 w-full rounded border border-slate-600 bg-slate-900 px-3 py-1.5 text-sm text-white"
                      />
                      <button
                        type="button"
                        disabled={busy || user.role !== 'admin' || detail.workflow.stage === 'closed'}
                        onClick={() =>
                          updateWorkflow(
                            { stage: 'closed', closure_notes: closureNotes, force_close: true },
                            'Case signed off and closed by supervisor.',
                          )
                        }
                        className="mt-2 rounded bg-emerald-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-600 disabled:opacity-40"
                      >
                        {detail.workflow.stage === 'closed'
                          ? `Closed by ${detail.workflow.approved_username ?? 'supervisor'}`
                          : user.role === 'admin'
                            ? 'Sign Off & Close Case'
                            : 'Supervisor Role Required to Close'}
                      </button>
                    </div>
                  </div>
                )}
              </>
            )}
          </section>
        </div>
      )}
    </div>
  )
}

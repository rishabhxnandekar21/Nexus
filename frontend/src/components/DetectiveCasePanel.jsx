import { useState } from 'react'
import { useNavigate } from 'react-router-dom'

import client from '../api/client'
import { ErrorStrip } from './Notice'

export default function DetectiveCasePanel({ caseId, onTaskChanged }) {
  const navigate = useNavigate()
  const [narrative, setNarrative] = useState(null)
  const [analysis, setAnalysis] = useState(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')

  const [question, setQuestion] = useState('')
  const [chatHistory, setChatHistory] = useState([])

  const runReconstruct = () => {
    setBusy('reconstruct')
    setError('')
    client
      .post(`/cases/${caseId}/detective/reconstruct`)
      .then((r) => setNarrative(r.data))
      .catch((err) => setError(err.response?.data?.detail ?? 'Narrative reconstruction failed.'))
      .finally(() => setBusy(''))
  }

  const runAnalyze = () => {
    setBusy('analyze')
    setError('')
    client
      .post(`/cases/${caseId}/detective/analyze`)
      .then((r) => {
        setAnalysis(r.data)
        onTaskChanged?.()
      })
      .catch((err) => setError(err.response?.data?.detail ?? 'Gap & lead analysis failed.'))
      .finally(() => setBusy(''))
  }

  const setLeadStatus = (taskId, status) => {
    setBusy(`lead-${taskId}`)
    client
      .patch(`/cases/${caseId}/tasks/${taskId}`, { status })
      .then(() => {
        setAnalysis((prev) =>
          prev
            ? {
                ...prev,
                proposed_leads: prev.proposed_leads.map((l) =>
                  l.id === taskId ? { ...l, status } : l,
                ),
              }
            : prev,
        )
        onTaskChanged?.()
      })
      .catch((err) => setError(err.response?.data?.detail ?? 'Could not update lead.'))
      .finally(() => setBusy(''))
  }

  const sendChat = (e) => {
    e.preventDefault()
    const q = question.trim()
    if (!q || busy) return
    const nextHist = [...chatHistory, { role: 'user', text: q }]
    setChatHistory(nextHist)
    setQuestion('')
    setBusy('chat')
    setError('')
    client
      .post(`/cases/${caseId}/detective/chat`, {
        question: q,
        history: nextHist.slice(-6).map((m) => ({ role: m.role, text: m.text })),
      })
      .then((r) => {
        setChatHistory((prev) => [
          ...prev,
          {
            role: 'assistant',
            text: r.data.answer,
            citations: r.data.citations ?? [],
            mode: r.data.mode,
          },
        ])
      })
      .catch((err) => setError(err.response?.data?.detail ?? 'Detective chat failed.'))
      .finally(() => setBusy(''))
  }

  return (
    <div className="space-y-4">
      {error && <ErrorStrip>{error}</ErrorStrip>}

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-700 bg-slate-800 p-4">
        <div>
          <h4 className="text-sm font-semibold text-white">
            Detective AI — Case-Grounded Investigation Copilot
          </h4>
          <p className="text-xs text-slate-400">
            Gate 4: AI reconstructs timelines, flags evidence gaps, and proposes next steps. Humans decide what enters active tasks.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            disabled={busy !== ''}
            onClick={runReconstruct}
            className="rounded bg-sky-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-600 disabled:opacity-50"
          >
            {busy === 'reconstruct' ? 'Reconstructing…' : 'Reconstruct Narrative'}
          </button>
          <button
            type="button"
            disabled={busy !== ''}
            onClick={runAnalyze}
            className="rounded bg-amber-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-600 disabled:opacity-50"
          >
            {busy === 'analyze' ? 'Analyzing Gaps…' : 'Analyze Gaps & Propose Leads'}
          </button>
        </div>
      </div>

      {narrative && (
        <section className="space-y-2 rounded-lg border border-slate-700 bg-slate-800 p-4">
          <div className="flex items-center justify-between">
            <h5 className="text-xs font-semibold uppercase tracking-wide text-sky-300">
              Reconstructed Case Narrative
            </h5>
            <span className="rounded bg-slate-900 px-2 py-0.5 font-mono text-[10px] text-slate-400">
              mode: {narrative.mode}
            </span>
          </div>
          <pre className="whitespace-pre-wrap font-sans text-sm leading-relaxed text-slate-200">
            {narrative.narrative}
          </pre>
          {narrative.citations?.length > 0 && (
            <div className="flex flex-wrap gap-1.5 pt-1">
              {narrative.citations.map((c) => (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => navigate(`/?center=${c.id}`)}
                  className="rounded bg-slate-900 px-2 py-0.5 text-xs text-sky-300 hover:bg-sky-900"
                >
                  {c.entity_type}: {c.name} (#{c.id})
                </button>
              ))}
            </div>
          )}
        </section>
      )}

      {analysis && (
        <div className="grid gap-4 lg:grid-cols-2">
          <section className="space-y-2 rounded-lg border border-slate-700 bg-slate-800 p-4">
            <div className="flex items-center justify-between">
              <h5 className="text-xs font-semibold uppercase tracking-wide text-amber-300">
                Evidence Gaps Detected ({analysis.gaps.length})
              </h5>
              <span className="rounded bg-slate-900 px-2 py-0.5 font-mono text-[10px] text-slate-400">
                {analysis.mode}
              </span>
            </div>
            <p className="text-xs text-slate-300">{analysis.summary}</p>
            {analysis.gaps.length === 0 ? (
              <p className="text-xs text-emerald-300">No critical gaps detected in visible scope.</p>
            ) : (
              <ul className="space-y-1.5">
                {analysis.gaps.map((g, i) => (
                  <li
                    key={i}
                    className={`rounded border px-3 py-1.5 text-xs ${
                      g.severity === 'high'
                        ? 'border-red-800 bg-red-950/40 text-red-200'
                        : 'border-amber-800 bg-amber-950/40 text-amber-200'
                    }`}
                  >
                    <strong className="uppercase">{g.severity}:</strong> {g.gap}
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="space-y-2 rounded-lg border border-slate-700 bg-slate-800 p-4">
            <h5 className="text-xs font-semibold uppercase tracking-wide text-emerald-300">
              Proposed Next Steps (Human Approval Required)
            </h5>
            {analysis.proposed_leads.length === 0 ? (
              <p className="text-xs text-slate-400">
                No new unqueued proposals (check Tasks &amp; Proposed Leads tab for existing items).
              </p>
            ) : (
              <ul className="space-y-2">
                {analysis.proposed_leads.map((lead) => (
                  <li key={lead.id} className="rounded border border-slate-700 bg-slate-900 p-2.5 text-xs">
                    <p className="font-medium text-white">{lead.title}</p>
                    <p className="mt-0.5 text-slate-400">{lead.rationale}</p>
                    {lead.status === 'proposed' ? (
                      <div className="mt-2 flex gap-2">
                        <button
                          type="button"
                          disabled={busy !== ''}
                          onClick={() => setLeadStatus(lead.id, 'open')}
                          className="rounded bg-emerald-700 px-2 py-0.5 text-white hover:bg-emerald-600"
                        >
                          Accept into Tasks
                        </button>
                        <button
                          type="button"
                          disabled={busy !== ''}
                          onClick={() => setLeadStatus(lead.id, 'dismissed')}
                          className="rounded border border-slate-600 px-2 py-0.5 text-slate-300 hover:bg-slate-700"
                        >
                          Dismiss
                        </button>
                      </div>
                    ) : (
                      <span className="mt-1 inline-block rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-emerald-300">
                        {lead.status}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      )}

      <section className="space-y-2 rounded-lg border border-slate-700 bg-slate-800 p-4">
        <h5 className="text-xs font-semibold uppercase tracking-wide text-slate-300">
          Multi-Turn Case Q&amp;A (Strictly Scoped to Case #{caseId})
        </h5>
        {chatHistory.length > 0 && (
          <div className="max-h-60 space-y-2 overflow-y-auto rounded border border-slate-700 bg-slate-900 p-3 text-xs">
            {chatHistory.map((m, idx) => (
              <div
                key={idx}
                className={`rounded p-2 ${
                  m.role === 'user' ? 'ml-10 bg-sky-900/60 text-white' : 'mr-10 bg-slate-800 text-slate-200'
                }`}
              >
                <p className="whitespace-pre-wrap">{m.text}</p>
                {m.citations?.length > 0 && (
                  <div className="mt-1.5 flex flex-wrap gap-1">
                    {m.citations.map((c) => (
                      <button
                        key={c.id}
                        type="button"
                        onClick={() => navigate(`/?center=${c.id}`)}
                        className="rounded bg-slate-700 px-1.5 py-0.5 text-[11px] text-sky-300 hover:bg-sky-800"
                      >
                        {c.name} (#{c.id})
                      </button>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
        <form onSubmit={sendChat} className="flex gap-2">
          <input
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Ask Detective AI about evidence, suspects, or gaps in this case…"
            className="min-w-0 flex-1 rounded border border-slate-600 bg-slate-900 px-3 py-1.5 text-sm text-white placeholder:text-slate-500"
          />
          <button
            type="submit"
            disabled={busy !== '' || !question.trim()}
            className="rounded bg-sky-700 px-4 py-1.5 text-xs font-medium text-white hover:bg-sky-600 disabled:opacity-50"
          >
            {busy === 'chat' ? 'Thinking…' : 'Ask Detective AI'}
          </button>
        </form>
      </section>
    </div>
  )
}

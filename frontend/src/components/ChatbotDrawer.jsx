import { useState } from 'react'
import { useNavigate } from 'react-router-dom'

import client from '../api/client'

export default function ChatbotDrawer() {
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const [question, setQuestion] = useState('')
  const [messages, setMessages] = useState([
    {
      role: 'assistant',
      text: 'Ask about any case, person, common link, connection probability, or incident pattern.',
      citations: [],
    },
  ])
  const [busy, setBusy] = useState(false)

  const send = (e) => {
    e.preventDefault()
    const q = question.trim()
    if (!q || busy) return
    const history = messages.slice(-6).map((m) => ({ role: m.role, text: m.text }))
    setMessages((prev) => [...prev, { role: 'user', text: q }])
    setQuestion('')
    setBusy(true)
    client
      .post('/query/chat', { question: q, history })
      .then((r) => {
        setMessages((prev) => [
          ...prev,
          {
            role: 'assistant',
            text: r.data.answer,
            citations: r.data.citations ?? [],
            patterns: r.data.patterns ?? [],
          },
        ])
      })
      .catch(() => {
        setMessages((prev) => [
          ...prev,
          { role: 'assistant', text: 'Could not reach the investigative query service.', citations: [] },
        ])
      })
      .finally(() => setBusy(false))
  }

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="fixed bottom-5 right-5 z-40 rounded-full bg-sky-600 px-4 py-2.5 text-sm font-semibold text-white shadow-lg hover:bg-sky-500"
      >
        {open ? 'Close AI Analyst' : 'AI Analyst Chat'}
      </button>

      {open && (
        <aside className="fixed bottom-16 right-5 z-40 flex h-[30rem] w-96 max-w-[calc(100vw-2rem)] flex-col rounded-xl border border-slate-600 bg-slate-900 shadow-2xl">
          <header className="border-b border-slate-700 bg-slate-800 px-4 py-2.5">
            <p className="text-sm font-semibold text-white">Nexus Investigative AI</p>
            <p className="text-xs text-slate-400">Agency-scoped search · cases, people, links &amp; patterns</p>
          </header>

          <div className="flex-1 space-y-3 overflow-y-auto p-3 text-sm">
            {messages.map((m, i) => (
              <div
                key={i}
                className={`rounded-lg p-2.5 ${
                  m.role === 'user'
                    ? 'ml-8 bg-sky-800/70 text-white'
                    : 'mr-4 border border-slate-700 bg-slate-800 text-slate-200'
                }`}
              >
                <p>{m.text}</p>
                {m.citations?.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-1">
                    {m.citations.map((c) => (
                      <button
                        key={c.id}
                        type="button"
                        onClick={() => navigate(`/?center=${c.id}`)}
                        className="rounded bg-slate-700 px-1.5 py-0.5 text-xs text-sky-300 hover:bg-sky-800 hover:text-white"
                      >
                        {c.entity_type}: {c.name} (#{c.id})
                      </button>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>

          <form onSubmit={send} className="flex gap-2 border-t border-slate-700 p-2.5">
            <input
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="Search case, person, or link…"
              className="min-w-0 flex-1 rounded border border-slate-600 bg-slate-800 px-2.5 py-1.5 text-sm text-white placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
            />
            <button
              type="submit"
              disabled={busy || !question.trim()}
              className="rounded bg-sky-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-sky-600 disabled:opacity-50"
            >
              {busy ? '…' : 'Ask'}
            </button>
          </form>
        </aside>
      )}
    </>
  )
}

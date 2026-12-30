import { useEffect, useState } from 'react'
import { Brain, Check, Sparkle, Trash, X } from '@phosphor-icons/react'
import {
  approveAndApplyMarsProposal,
  deleteMarsCustomAgent,
  deleteMarsLesson,
  getMarsEvolutionStatus,
  rejectMarsProposal,
  runMarsSelfReflection,
  type ApiEvolutionStatus,
} from '../api'

export function SelfEvolutionPanel({
  apiState,
  onToast,
  onChanged,
}: {
  apiState: 'checking' | 'connected' | 'offline'
  onToast: (message: string) => void
  onChanged?: () => void
}) {
  const [status, setStatus] = useState<ApiEvolutionStatus | null>(null)
  const [busy, setBusy] = useState(false)
  const [actingId, setActingId] = useState<string | null>(null)

  const refresh = () => {
    if (apiState !== 'connected') return
    void getMarsEvolutionStatus().then(setStatus).catch(() => setStatus(null))
  }

  useEffect(() => {
    refresh()
  }, [apiState])

  const triggerReflection = async () => {
    if (busy || apiState !== 'connected') return
    setBusy(true)
    try {
      const res = await runMarsSelfReflection({ use_model: true })
      onToast(
        `Self-reflection score ${res.reflection.performance_score}/100 · ${res.proposals_created.length} new upgrade proposal(s) awaiting approval.`,
      )
      refresh()
      onChanged?.()
    } catch (error) {
      onToast(error instanceof Error ? error.message : 'Self-reflection failed.')
    } finally {
      setBusy(false)
    }
  }

  const approve = async (id: string) => {
    setActingId(id)
    try {
      const updated = await approveAndApplyMarsProposal(id)
      onToast(`${updated.title}: ${updated.result_note}`)
      refresh()
      onChanged?.()
    } catch (error) {
      onToast(error instanceof Error ? error.message : 'Could not apply proposal.')
    } finally {
      setActingId(null)
    }
  }

  const reject = async (id: string) => {
    setActingId(id)
    try {
      await rejectMarsProposal(id)
      onToast('Upgrade proposal declined.')
      refresh()
      onChanged?.()
    } catch (error) {
      onToast(error instanceof Error ? error.message : 'Could not decline proposal.')
    } finally {
      setActingId(null)
    }
  }

  return (
    <section className="content-section ops-card" aria-label="Self-reflection and capability evolution">
      <div className="section-heading">
        <div>
          <h2>Self-reflection &amp; capability evolution</h2>
          <p>M.A.R.S reviews its own task performance, detects missing agents/APIs/MCPs/tools, and requests permission before adding vetted upgrades.</p>
        </div>
        <button
          type="button"
          className="inspector-primary-btn"
          disabled={apiState !== 'connected' || busy}
          onClick={() => void triggerReflection()}
        >
          <Sparkle size={14} /> {busy ? 'Reflecting…' : 'Run self-reflection'}
        </button>
      </div>

      {status && (
        <div className="metrics-strip">
          <div><strong>{status.latest_score !== null ? `${status.latest_score}/100` : '—'}</strong><span>Latest score</span></div>
          <div><strong>{status.pending_proposals}</strong><span>Pending upgrades</span></div>
          <div><strong>{status.active_lessons_count}</strong><span>Learned lessons</span></div>
          <div><strong>{status.custom_agents_count}</strong><span>Custom agents</span></div>
        </div>
      )}

      {status && status.proposals.length > 0 && (
        <div className="ops-stack">
          {status.proposals.map((prop) => (
            <article className="ops-item" key={prop.id}>
              <div className="ops-item-top">
                <strong>{prop.title}</strong>
                <div className="studio-card-actions">
                  <span className="hud-pill info">{prop.kind.replaceAll('_', ' ')}</span>
                  <span className={'risk-badge risk-' + prop.risk_level.toLowerCase()}>{prop.risk_level}</span>
                  <span className={'hud-pill ' + (prop.status === 'approved_applied' ? 'ok' : prop.status === 'pending_approval' ? 'warn' : '')}>
                    {prop.status.replaceAll('_', ' ')}
                  </span>
                </div>
              </div>
              <p><strong>Shortcoming:</strong> {prop.shortcoming}</p>
              <p className="inspector-muted">{prop.rationale}</p>
              {prop.result_note && <small>{prop.result_note}</small>}
              {prop.status === 'pending_approval' && (
                <div className="studio-card-actions">
                  <button
                    type="button"
                    className="inspector-primary-btn"
                    disabled={actingId === prop.id}
                    onClick={() => void approve(prop.id)}
                  >
                    <Check size={13} /> {actingId === prop.id ? 'Applying…' : 'Approve & apply'}
                  </button>
                  <button
                    type="button"
                    className="archive-project-button"
                    disabled={actingId === prop.id}
                    onClick={() => void reject(prop.id)}
                  >
                    <X size={13} /> Decline
                  </button>
                </div>
              )}
            </article>
          ))}
        </div>
      )}

      {status && status.lessons.length > 0 && (
        <div className="ops-stack">
          <h3>Active learned lessons</h3>
          <ul className="gap-list">
            {status.lessons.map((l) => (
              <li className="gap-row" key={l.id}>
                <div className="gap-row-top">
                  <strong><Brain size={14} /> {l.category}</strong>
                  <button
                    type="button"
                    className="archive-project-button"
                    aria-label="Remove lesson"
                    onClick={() => void deleteMarsLesson(l.id).then(() => { refresh(); onToast('Lesson removed.') })}
                  >
                    <Trash size={12} />
                  </button>
                </div>
                <p>{l.lesson}</p>
              </li>
            ))}
          </ul>
        </div>
      )}

      {status && status.custom_agents.length > 0 && (
        <div className="ops-stack">
          <h3>Custom specialist agents</h3>
          <div className="ops-grid">
            {status.custom_agents.map((a) => (
              <article className="ops-item" key={a.id}>
                <div className="ops-item-top">
                  <strong>{a.name}</strong>
                  <button
                    type="button"
                    className="archive-project-button"
                    aria-label={`Remove ${a.name}`}
                    onClick={() => void deleteMarsCustomAgent(a.id).then(() => { refresh(); onToast('Custom agent removed.') })}
                  >
                    <Trash size={12} />
                  </button>
                </div>
                <p>{a.description}</p>
                <small>Max autonomous risk: {a.max_risk_autonomous} · Tools: {a.allowed_tools.join(', ')}</small>
              </article>
            ))}
          </div>
        </div>
      )}

      {status && status.reflections.length > 0 && (
        <div className="ops-stack">
          <h3>Recent reflection log</h3>
          {status.reflections.slice(0, 4).map((r) => (
            <article className="ops-item" key={r.id}>
              <div className="ops-item-top">
                <strong>{r.id} · {r.trigger}</strong>
                <span className={'hud-pill ' + (r.performance_score >= 80 ? 'ok' : 'warn')}>
                  {r.performance_score}/100
                </span>
              </div>
              <p>{r.summary}</p>
            </article>
          ))}
        </div>
      )}
    </section>
  )
}

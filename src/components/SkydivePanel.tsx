import { useEffect, useState, type FormEvent } from 'react'
import {
  Crosshair,
  Eye,
  LockOpen,
  Play,
  ShieldCheck,
  ShieldWarning,
  SpeakerHigh,
  Stop,
} from '@phosphor-icons/react'
import {
  executeMarsSkydiveAction,
  getMarsSkydiveCaptureUrl,
  getMarsSkydiveStatus,
  proposeMarsSkydiveAction,
  requestMarsSkydivePermissions,
  runMarsSkydiveGuide,
  type ApiSkydiveActionProposal,
  type ApiSkydiveGuideResponse,
  type ApiSkydiveStatus,
} from '../api'

export function SkydivePanel({
  apiState,
  emergencyStopped,
  externalGuide,
  onSpeak,
  onToast,
  onEmergencyStop,
}: {
  apiState: 'checking' | 'connected' | 'offline'
  emergencyStopped: boolean
  externalGuide?: ApiSkydiveGuideResponse | null
  onSpeak: (text: string) => void
  onToast: (message: string) => void
  onEmergencyStop: () => void
}) {
  const [status, setStatus] = useState<ApiSkydiveStatus | null>(null)
  const [mode, setMode] = useState<'guide' | 'execute'>('guide')
  const [prompt, setPrompt] = useState('')
  const [confirmEach, setConfirmEach] = useState(true)
  const [busy, setBusy] = useState(false)
  const [guide, setGuide] = useState<ApiSkydiveGuideResponse | null>(externalGuide ?? null)
  const [proposal, setProposal] = useState<ApiSkydiveActionProposal | null>(null)
  const [actionLog, setActionLog] = useState<string[]>([])

  useEffect(() => {
    if (externalGuide) {
      setGuide(externalGuide)
      setMode('guide')
    }
  }, [externalGuide])

  const loadStatus = () => {
    if (apiState !== 'connected') return
    void getMarsSkydiveStatus().then(setStatus).catch(() => setStatus(null))
  }

  useEffect(() => {
    loadStatus()
  }, [apiState])

  const requestPerms = async () => {
    try {
      const updated = await requestMarsSkydivePermissions()
      setStatus(updated)
      onToast(
        updated.screen_recording && updated.accessibility
          ? 'Screen Recording and Accessibility permissions granted.'
          : 'macOS permission prompts triggered. Enable M.A.R.S / Terminal in System Settings → Privacy & Security.',
      )
    } catch {
      onToast('Could not request macOS permissions.')
    }
  }

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (!prompt.trim() || busy || emergencyStopped) return
    setBusy(true)
    try {
      if (mode === 'guide') {
        const res = await runMarsSkydiveGuide(prompt.trim())
        setGuide(res)
        setProposal(null)
        onSpeak(res.spoken_reply)
        setActionLog((cur) => [`GUIDE · ${res.frontmost_app}: ${res.summary.slice(0, 120)}`, ...cur].slice(0, 12))
      } else {
        const next = await proposeMarsSkydiveAction(prompt.trim())
        setProposal(next)
        setGuide(null)
        onSpeak(next.spoken_reply)
        if (!confirmEach && next.auto_executable) {
          await executeProposal(next, false)
        }
      }
    } catch (error) {
      onToast(error instanceof Error ? error.message : 'Skydive capture failed.')
    } finally {
      setBusy(false)
    }
  }

  const executeProposal = async (target: ApiSkydiveActionProposal, confirmed: boolean) => {
    if (target.action === 'done' || target.action === 'ask_user') return
    setBusy(true)
    try {
      const res = await executeMarsSkydiveAction({
        action: target.action,
        proposal_id: target.id,
        x_pct: target.x_pct,
        y_pct: target.y_pct,
        text: target.text,
        key: target.key,
        modifiers: target.modifiers,
        scroll_dx: target.scroll_dx,
        scroll_dy: target.scroll_dy,
        app_name: target.app_name,
        label: target.label,
        risk_level: target.risk_level,
        confirmed,
      })
      setActionLog((cur) => [`EXEC · ${target.action} "${target.label}" (${res.risk_level})`, ...cur].slice(0, 12))
      onToast(`Executed ${target.action}: ${target.label}`)
      setProposal(null)
    } catch (error) {
      onToast(error instanceof Error ? error.message : 'Skydive action blocked or failed.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="screen skydive-screen">
      <div className="page-heading">
        <div>
          <div className="eyebrow">SKYDIVE · LIVE VISION & COMPUTER CONTROL</div>
          <h1>Skydive HUD</h1>
          <p>Capture your Mac screen, project J.A.R.V.I.S. target reticles to guide you, or approve policy-gated cursor and keyboard actions.</p>
        </div>
        <div className="skydive-header-actions">
          <button type="button" className="archive-project-button" onClick={loadStatus}>Refresh status</button>
          <button type="button" className="emergency-stop-btn" onClick={onEmergencyStop}>
            <Stop size={13} /> Stop control
          </button>
        </div>
      </div>

      <div className="skydive-telemetry-bar">
        <span className={'hud-pill ' + (status?.screen_recording ? 'ok' : 'warn')}>
          <Eye size={13} /> Screen Recording: {status?.screen_recording ? 'GRANTED' : 'REQUIRED'}
        </span>
        <span className={'hud-pill ' + (status?.accessibility ? 'ok' : 'warn')}>
          <Crosshair size={13} /> Accessibility: {status?.accessibility ? 'GRANTED' : 'REQUIRED'}
        </span>
        <span className="hud-pill info">Active app: {status?.frontmost_app ?? 'Unknown'}</span>
        <span className="hud-pill info">{status ? `${status.screen_width}×${status.screen_height}` : 'Display —'}</span>
        {(!status?.screen_recording || !status?.accessibility) && (
          <button type="button" className="inspect-task-btn" disabled={apiState !== 'connected'} onClick={() => void requestPerms()}>
            <LockOpen size={13} /> Grant macOS permissions
          </button>
        )}
      </div>

      <section className="content-section hud-panel skydive-command">
        <div className="composer-mode-row" role="group" aria-label="Skydive mode">
          <button type="button" className={'mode-pill' + (mode === 'guide' ? ' active' : '')} onClick={() => setMode('guide')}>
            <Eye size={12} /> Guide Mode (R0 · Annotate)
          </button>
          <button type="button" className={'mode-pill' + (mode === 'execute' ? ' active' : '')} onClick={() => setMode('execute')}>
            <Crosshair size={12} /> Execute Mode (R2/R3 · Control)
          </button>
          {mode === 'execute' && (
            <label className="composer-check">
              <input type="checkbox" checked={confirmEach} onChange={(e) => setConfirmEach(e.currentTarget.checked)} />
              <span>Confirm each action</span>
            </label>
          )}
        </div>

        <form className="memory-form" onSubmit={(e) => void submit(e)}>
          <input
            value={prompt}
            onChange={(e) => setPrompt(e.currentTarget.value)}
            placeholder={
              mode === 'guide'
                ? 'e.g. Where do I enable dark mode, or explain what is on my screen…'
                : 'e.g. Open Safari, click the search bar, or scroll down…'
            }
            aria-label="Skydive instruction"
          />
          <button type="submit" disabled={apiState !== 'connected' || !prompt.trim() || busy || emergencyStopped}>
            <Crosshair size={14} />
            {busy ? 'Scanning…' : mode === 'guide' ? 'Scan & guide' : 'Propose step'}
          </button>
        </form>
      </section>

      {(guide || proposal) && (
        <section className="skydive-stage hud-panel content-section">
          <div className="skydive-canvas-wrap">
            <img
              src={getMarsSkydiveCaptureUrl((guide?.capture_id ?? proposal?.capture_id) || '')}
              alt="Captured macOS screen annotated by M.A.R.S Skydive"
              className="skydive-screenshot"
            />
            {guide?.annotations.map((ann, idx) => (
              <div
                key={`${ann.label}-${idx}`}
                className={`skydive-reticle kind-${ann.kind}`}
                style={{
                  left: `${ann.x_pct}%`,
                  top: `${ann.y_pct}%`,
                  width: ann.kind === 'box' ? `${Math.max(4, ann.w_pct)}%` : '38px',
                  height: ann.kind === 'box' ? `${Math.max(4, ann.h_pct)}%` : '38px',
                }}
              >
                <span className="reticle-index">{idx + 1}</span>
                <span className="reticle-tag">{ann.label}</span>
              </div>
            ))}
            {proposal && proposal.action !== 'done' && proposal.action !== 'ask_user' && (
              <div
                className="skydive-reticle kind-target"
                style={{ left: `${proposal.x_pct}%`, top: `${proposal.y_pct}%` }}
              >
                <span className="reticle-tag">{proposal.action}: {proposal.label}</span>
              </div>
            )}
          </div>

          <div className="skydive-sidebar">
            {guide && (
              <>
                <div className="ops-item-top">
                  <h2>HUD Guidance · {guide.frontmost_app}</h2>
                  <button type="button" className="archive-project-button" onClick={() => onSpeak(guide.spoken_reply)}>
                    <SpeakerHigh size={12} /> Speak
                  </button>
                </div>
                <p className="inspector-lead">{guide.summary}</p>
                <ol className="skydive-annotations-list">
                  {guide.annotations.map((ann, idx) => (
                    <li key={`${ann.label}-${idx}`}>
                      <span className="dag-step-key">{idx + 1}</span>
                      <div><strong>{ann.label}</strong><p>{ann.explanation}</p></div>
                    </li>
                  ))}
                </ol>
              </>
            )}

            {proposal && (
              <>
                <div className="ops-item-top">
                  <h2>Proposed action</h2>
                  <span className={'risk-badge risk-' + proposal.risk_level.toLowerCase()}>{proposal.risk_level}</span>
                </div>
                <p className="inspector-lead"><strong>{proposal.action}</strong> — {proposal.label}</p>
                <p className="inspector-muted">{proposal.reason}</p>
                {proposal.text && <pre className="node-output">{proposal.text}</pre>}
                <div className="skydive-action-btns">
                  {proposal.action !== 'done' && proposal.action !== 'ask_user' && (
                    <button
                      type="button"
                      className="inspector-primary-btn"
                      disabled={busy || emergencyStopped || proposal.risk_level === 'R4'}
                      onClick={() => void executeProposal(proposal, true)}
                    >
                      <Play size={13} />
                      {proposal.risk_level === 'R3' ? 'Confirm & Execute (R3)' : 'Approve & Execute'}
                    </button>
                  )}
                  <button type="button" className="archive-project-button" onClick={() => setProposal(null)}>Dismiss</button>
                </div>
              </>
            )}
          </div>
        </section>
      )}

      {actionLog.length > 0 && (
        <section className="content-section ops-card">
          <h2>Skydive session log</h2>
          <ul className="gap-list">
            {actionLog.map((line, i) => <li className="gap-row" key={i}><p>{line}</p></li>)}
          </ul>
        </section>
      )}

      <div className="capability-principle">
        <div className="principle-icon">{status?.screen_recording && status?.accessibility ? <ShieldCheck size={20} /> : <ShieldWarning size={20} />}</div>
        <div>
          <strong>Human-in-the-loop computer control.</strong>
          <p>On-screen text is treated as untrusted data to block prompt injections. R3 actions (passwords, sending messages, deleting files) always require explicit confirmation; R4 operations are blocked.</p>
        </div>
      </div>
    </div>
  )
}

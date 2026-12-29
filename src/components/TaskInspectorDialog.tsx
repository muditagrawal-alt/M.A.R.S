import { useEffect, useRef, useState } from 'react'
import {
  CheckCircle,
  Paperclip,
  Play,
  ShieldCheck,
  Sparkle,
  WarningCircle,
  X,
} from '@phosphor-icons/react'
import {
  deleteMarsTaskAttachment,
  downloadMarsTaskAttachment,
  executeMarsTask,
  getMarsTaskAttachments,
  getMarsTaskPlan,
  planExistingMarsTask,
  uploadMarsTaskAttachment,
  type ApiProject,
  type ApiTaskAttachment,
  type ApiTaskPlanDetail,
  type RiskLevel,
  type UiTask,
} from '../api'

const RISK_LABEL: Record<RiskLevel, string> = {
  R0: 'R0 · Read-only',
  R1: 'R1 · Local reversible',
  R2: 'R2 · Scoped change',
  R3: 'R3 · Approval required',
  R4: 'R4 · Blocked by policy',
}

function formatBytes(bytes: number) {
  return bytes < 1024 * 1024
    ? `${Math.max(1, Math.round(bytes / 1024))} KB`
    : `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

export function TaskInspectorDialog({
  task,
  projects,
  apiState,
  modelConfigured,
  emergencyStopped,
  initialPlan,
  onClose,
  onPlanned,
  onCancelTask,
  onToast,
}: {
  task: UiTask | null
  projects: ApiProject[]
  apiState: 'checking' | 'connected' | 'offline'
  modelConfigured: boolean
  emergencyStopped: boolean
  initialPlan?: ApiTaskPlanDetail | null
  onClose: () => void
  onPlanned: (detail: ApiTaskPlanDetail) => void
  onCancelTask: (task: UiTask) => void
  onToast: (message: string) => void
}) {
  const dialogRef = useRef<HTMLDialogElement | null>(null)
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const [planDetail, setPlanDetail] = useState<ApiTaskPlanDetail | null>(null)
  const [loadingPlan, setLoadingPlan] = useState(false)
  const [planError, setPlanError] = useState('')
  const [generating, setGenerating] = useState(false)
  const [executing, setExecuting] = useState(false)
  const [attachments, setAttachments] = useState<ApiTaskAttachment[]>([])
  const [uploading, setUploading] = useState(false)

  const [projectId, setProjectId] = useState('')
  const [includePrefs, setIncludePrefs] = useState(false)
  const [includeProjectMemory, setIncludeProjectMemory] = useState(false)
  const [includeFileMeta, setIncludeFileMeta] = useState(false)

  useEffect(() => {
    const dialog = dialogRef.current
    if (!dialog) return
    if (task) {
      if (!dialog.open) dialog.showModal()
    } else if (dialog.open) {
      dialog.close()
    }
  }, [task])

  // Safari / WKWebView fallback for <dialog closedby="any"> light-dismiss.
  useEffect(() => {
    const dialog = dialogRef.current
    if (!dialog || 'closedBy' in HTMLDialogElement.prototype) return
    let pressedOutside = false
    const isOutside = (event: PointerEvent) => {
      const rect = dialog.getBoundingClientRect()
      return (
        event.clientX < rect.left ||
        event.clientX > rect.right ||
        event.clientY < rect.top ||
        event.clientY > rect.bottom
      )
    }
    const onPointerDown = (event: PointerEvent) => {
      pressedOutside = isOutside(event)
    }
    const onPointerUp = (event: PointerEvent) => {
      if (pressedOutside && isOutside(event) && dialog.open) dialog.close()
    }
    dialog.addEventListener('pointerdown', onPointerDown)
    dialog.addEventListener('pointerup', onPointerUp)
    return () => {
      dialog.removeEventListener('pointerdown', onPointerDown)
      dialog.removeEventListener('pointerup', onPointerUp)
    }
  }, [])

  useEffect(() => {
    if (!task) {
      setPlanDetail(null)
      setPlanError('')
      setAttachments([])
      return
    }
    setProjectId(task.project_id ?? '')
    setIncludePrefs(false)
    setIncludeProjectMemory(false)
    setIncludeFileMeta(false)
    setPlanError('')

    if (initialPlan && initialPlan.task.id === task.id) {
      setPlanDetail(initialPlan)
    } else if (apiState === 'connected' && task.plan_status === 'planned') {
      let active = true
      setLoadingPlan(true)
      void getMarsTaskPlan(task.id)
        .then((result) => { if (active) setPlanDetail(result) })
        .catch(() => { if (active) setPlanError('Could not load the stored plan from the local API.') })
        .finally(() => { if (active) setLoadingPlan(false) })
      return () => { active = false }
    } else {
      setPlanDetail(null)
    }
  }, [task?.id, task?.plan_status, apiState, initialPlan])

  useEffect(() => {
    if (!task || apiState !== 'connected' || task.id.startsWith('PREVIEW-')) {
      setAttachments([])
      return
    }
    let active = true
    void getMarsTaskAttachments(task.id)
      .then((rows) => { if (active) setAttachments(rows) })
      .catch(() => { if (active) setAttachments([]) })
    return () => { active = false }
  }, [task?.id, apiState])

  const generatePlan = async () => {
    if (!task || generating) return
    setGenerating(true)
    setPlanError('')
    try {
      const detail = await planExistingMarsTask(task.id, {
        project_id: projectId || null,
        include_personal_preferences: includePrefs,
        include_project_memory: includeProjectMemory,
        include_project_files_metadata: includeFileMeta,
      })
      setPlanDetail(detail)
      onPlanned(detail)
      onToast(`Plan created (${detail.nodes.length} steps · ${detail.plan.overall_risk_level}). Execution stays disconnected.`)
    } catch (error) {
      setPlanError(error instanceof Error ? error.message : 'The Supervisor could not generate a plan.')
    } finally {
      setGenerating(false)
    }
  }

  const runPlan = async () => {
    if (!task || executing) return
    setExecuting(true)
    setPlanError('')
    try {
      const result = await executeMarsTask(task.id)
      const refreshed = await getMarsTaskPlan(task.id)
      setPlanDetail(refreshed)
      onPlanned(refreshed)
      onToast(result.detail)
    } catch (error) {
      setPlanError(error instanceof Error ? error.message : 'Execution failed.')
    } finally {
      setExecuting(false)
    }
  }

  const uploadAttachment = async (file: File) => {
    if (!task) return
    setUploading(true)
    try {
      const record = await uploadMarsTaskAttachment(task.id, file)
      setAttachments((current) => [...current, record])
      onToast(`${record.filename} attached locally. It is not sent to a model automatically.`)
    } catch (error) {
      onToast(error instanceof Error ? error.message : 'The attachment could not be uploaded.')
    } finally {
      setUploading(false)
    }
  }

  const removeAttachment = async (attachment: ApiTaskAttachment) => {
    if (!task) return
    try {
      await deleteMarsTaskAttachment(task.id, attachment.id)
      setAttachments((current) => current.filter((item) => item.id !== attachment.id))
      onToast(`${attachment.filename} removed.`)
    } catch {
      onToast('The attachment could not be removed.')
    }
  }

  const linkedProject = task?.project_id
    ? projects.find((project) => project.id === task.project_id)
    : undefined

  return (
    <dialog
      ref={dialogRef}
      className="inspector-dialog"
      aria-labelledby="task-inspector-title"
      onClose={() => {
        if (dialogRef.current) dialogRef.current.returnValue = ''
        onClose()
      }}
      {...({ closedby: 'any' } as Record<string, string>)}
    >
      {task && (
        <div className="inspector-shell">
          <header className="inspector-header">
            <div className="inspector-heading">
              <div className="inspector-overline">
                <span>{task.id}</span>
                <span className={'task-status ' + task.status.toLowerCase()}><i />{task.status}</span>
                {task.plan_status === 'planned' && <span className="plan-pill">PLANNED</span>}
                {(planDetail?.plan.overall_risk_level ?? task.risk_level) && (
                  <span className={'risk-badge risk-' + (planDetail?.plan.overall_risk_level ?? task.risk_level ?? 'R0').toLowerCase()}>
                    {RISK_LABEL[planDetail?.plan.overall_risk_level ?? task.risk_level ?? 'R0']}
                  </span>
                )}
              </div>
              <h1 id="task-inspector-title">{task.title}</h1>
              <p className="inspector-sub">
                {linkedProject ? `Project: ${linkedProject.name} · ` : ''}
                {task.agent} · {task.time}
              </p>
            </div>
            <button type="button" className="inspector-close" onClick={() => dialogRef.current?.close()} aria-label="Close task inspector">
              <X size={18} />
            </button>
          </header>

          <div className="inspector-body">
            {loadingPlan && <p className="inspector-muted">Loading Supervisor plan…</p>}
            {planError && <p className="inspector-error" role="alert"><WarningCircle size={15} />{planError}</p>}

            {planDetail ? (
              <>
                <section className="inspector-section">
                  <div className="inspector-section-title">
                    <Sparkle size={15} />
                    <h2>Interpreted intent</h2>
                    <span className="intent-chip">{planDetail.plan.intent.interaction_type}</span>
                    <span className="intent-chip muted">Ambiguity: {planDetail.plan.intent.ambiguity_level}</span>
                  </div>
                  <p className="inspector-lead">{planDetail.plan.intent.summary}</p>
                  <div className="intent-meta-grid">
                    <div>
                      <span className="meta-label">Expected deliverables</span>
                      <p>{planDetail.plan.intent.expected_deliverables.join(' · ') || 'None specified'}</p>
                    </div>
                    <div>
                      <span className="meta-label">Entities</span>
                      <p>{planDetail.plan.intent.entities.join(', ') || 'None extracted'}</p>
                    </div>
                    <div>
                      <span className="meta-label">Constraints</span>
                      <p>{planDetail.plan.intent.constraints.join(' · ') || 'None stated'}</p>
                    </div>
                    <div>
                      <span className="meta-label">Missing information</span>
                      <p>{planDetail.plan.intent.missing_information.join(' · ') || 'None flagged'}</p>
                    </div>
                  </div>
                </section>

                <section className="inspector-section policy-strip">
                  <ShieldCheck size={17} />
                  <div>
                    <strong>Policy evaluation</strong>
                    <p>{planDetail.plan.policy_summary}</p>
                    <small>
                      Context shared: {planDetail.plan.context_manifest.items.length
                        ? planDetail.plan.context_manifest.items.map((item) => `${item.category}: ${item.label}`).join(' · ')
                        : 'No personal or project context included.'}
                    </small>
                  </div>
                </section>

                {planDetail.plan.capability_gaps.gaps.length > 0 && (
                  <section className="inspector-section">
                    <div className="inspector-section-title">
                      <h2>Capability check</h2>
                      <span className="soft-count">{planDetail.plan.capability_gaps.total_required}</span>
                    </div>
                    <ul className="gap-list">
                      {planDetail.plan.capability_gaps.gaps.map((gap) => (
                        <li className={'gap-row gap-' + gap.status} key={gap.requirement}>
                          <div className="gap-row-top">
                            <strong>{gap.requirement}</strong>
                            <span className={'gap-status-badge ' + gap.status}>
                              {gap.status.replaceAll('_', ' ')}
                            </span>
                          </div>
                          <p>{gap.detail}</p>
                          <small>{gap.recommendation}</small>
                        </li>
                      ))}
                    </ul>
                  </section>
                )}

                <section className="inspector-section">
                  <div className="inspector-section-title">
                    <h2>Execution plan (DAG)</h2>
                    <span className="soft-count">{String(planDetail.nodes.length).padStart(2, '0')}</span>
                    {task.status !== 'Cancelled' && task.status !== 'Complete' && (
                      <button
                        type="button"
                        className="inspector-primary-btn"
                        disabled={apiState !== 'connected' || !modelConfigured || emergencyStopped || executing}
                        onClick={() => void runPlan()}
                      >
                        <Play size={13} />
                        {executing ? 'Running…' : planDetail.nodes.some((n) => n.status === 'completed') ? 'Resume plan' : 'Execute plan'}
                      </button>
                    )}
                  </div>
                  <p className="inspector-lead">{planDetail.plan.plan_summary}</p>
                  <ol className="dag-list">
                    {planDetail.nodes.map((node) => (
                      <li className={'dag-node status-' + node.status} key={node.id}>
                        <div className="dag-node-top">
                          <span className="dag-step-key">{node.step_key}</span>
                          <h3>{node.title}</h3>
                          <span className={'risk-badge risk-' + node.risk_level.toLowerCase()}>{node.risk_level}</span>
                          <span className={'policy-badge policy-' + node.policy_decision}>
                            {node.policy_decision.replaceAll('_', ' ')}
                          </span>
                        </div>
                        <p>{node.description}</p>
                        <div className="dag-node-meta">
                          <span>Role: <b>{node.agent_role}</b></span>
                          {node.depends_on.length > 0 && <span>Depends on: <b>{node.depends_on.join(', ')}</b></span>}
                          {node.required_capability && (
                            <span>Capability: <b>{node.required_capability}</b> ({node.capability_status.replaceAll('_', ' ')})</span>
                          )}
                          <span>Status: <b>{node.status.replaceAll('_', ' ')}</b></span>
                        </div>
                        <div className="dag-node-footer">
                          <span><CheckCircle size={13} />Verify: {node.verification_criteria}</span>
                          {node.approval_id && <span className="approval-ref">Approval: {node.approval_id}</span>}
                        </div>
                        {node.output_text && (
                          <pre className="node-output">{node.output_text}</pre>
                        )}
                      </li>
                    ))}
                  </ol>
                  <p className="inspector-footnote">
                    Generated via {planDetail.plan.provider} · {planDetail.plan.model}. Steps run via specialist agents and the Tool Broker; R3 steps pause for approval and R4 steps remain blocked.
                  </p>
                </section>
              </>
            ) : task.status === 'Queued' && !task.id.startsWith('PREVIEW-') ? (
              <section className="inspector-section planner-box">
                <h2>Generate a structured plan</h2>
                <p>
                  Ask the Supervisor to interpret this objective, detect local capability gaps on your Mac,
                  and run the Policy Engine (R0–R4). Nothing executes automatically.
                </p>
                <div className="planner-options">
                  <label htmlFor="inspector-project">
                    Link project
                    <select id="inspector-project" value={projectId} onChange={(e) => setProjectId(e.currentTarget.value)}>
                      <option value="">No project</option>
                      {projects.map((project) => (
                        <option key={project.id} value={project.id}>{project.name}</option>
                      ))}
                    </select>
                  </label>
                  <label className="check-option">
                    <input type="checkbox" checked={includePrefs} onChange={(e) => setIncludePrefs(e.currentTarget.checked)} />
                    <span>Include personal preferences</span>
                  </label>
                  <label className="check-option">
                    <input
                      type="checkbox"
                      disabled={!projectId}
                      checked={includeProjectMemory && Boolean(projectId)}
                      onChange={(e) => setIncludeProjectMemory(e.currentTarget.checked)}
                    />
                    <span>Include project memories</span>
                  </label>
                  <label className="check-option">
                    <input
                      type="checkbox"
                      disabled={!projectId}
                      checked={includeFileMeta && Boolean(projectId)}
                      onChange={(e) => setIncludeFileMeta(e.currentTarget.checked)}
                    />
                    <span>Include project file names & sizes (no file contents)</span>
                  </label>
                </div>
                <button
                  type="button"
                  className="inspector-primary-btn"
                  disabled={apiState !== 'connected' || !modelConfigured || emergencyStopped || generating}
                  onClick={() => void generatePlan()}
                >
                  <Sparkle size={15} />
                  {generating ? 'Interpreting & planning…' : 'Plan with Supervisor'}
                </button>
                {!modelConfigured && <p className="inspector-muted">Configure a model provider (Gemini, NVIDIA, or Groq fallback) to enable planning.</p>}
                {emergencyStopped && <p className="inspector-muted">M.A.R.S is paused by emergency stop.</p>}
              </section>
            ) : (
              <p className="inspector-muted">{task.detail}</p>
            )}

            {apiState === 'connected' && !task.id.startsWith('PREVIEW-') && (
              <section className="inspector-section">
                <div className="inspector-section-title">
                  <Paperclip size={15} />
                  <h2>Attachments</h2>
                  <span className="soft-count">{attachments.length}/5</span>
                  <input
                    ref={fileInputRef}
                    className="project-file-input"
                    type="file"
                    accept=".csv,.docx,.heic,.heif,.jpeg,.jpg,.json,.md,.pdf,.png,.txt,.webp"
                    onChange={(event) => {
                      const file = event.currentTarget.files?.[0]
                      if (file) void uploadAttachment(file)
                      event.currentTarget.value = ''
                    }}
                  />
                  <button
                    type="button"
                    className="archive-project-button"
                    disabled={uploading || attachments.length >= 5}
                    onClick={() => fileInputRef.current?.click()}
                  >
                    {uploading ? 'Uploading…' : 'Attach file'}
                  </button>
                </div>
                {attachments.length ? (
                  <div className="project-files">
                    {attachments.map((file) => (
                      <div className="project-file-row" key={file.id}>
                        <button type="button" className="project-file-download" onClick={() => downloadMarsTaskAttachment(task.id, file.id)}>
                          <span>{file.filename}</span>
                          <small>{formatBytes(file.size_bytes)}</small>
                        </button>
                        <button type="button" className="project-file-remove" aria-label={`Remove ${file.filename}`} onClick={() => void removeAttachment(file)}>×</button>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="inspector-muted">No files attached. Attachments stay local on your Mac (up to 5 files, 15 MB each).</p>
                )}
              </section>
            )}
          </div>

          <footer className="inspector-footer">
            {task.status === 'Queued' && apiState === 'connected' && !task.id.startsWith('PREVIEW-') ? (
              <button type="button" className="cancel-task" onClick={() => { onCancelTask(task); dialogRef.current?.close() }}>
                <X size={14} />Cancel task
              </button>
            ) : <span />}
            <button type="button" className="quiet-action" onClick={() => dialogRef.current?.close()}>Close</button>
          </footer>
        </div>
      )}
    </dialog>
  )
}

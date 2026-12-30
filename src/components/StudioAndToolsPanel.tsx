import { useEffect, useState, type ChangeEvent, type FormEvent } from 'react'
import {
  ArrowSquareOut,
  CheckCircle,
  DownloadSimple,
  Eye,
  FilmSlate,
  Play,
  Sparkle,
  Stop,
  TerminalWindow,
  Trash,
  UploadSimple,
  Wrench,
} from '@phosphor-icons/react'
import {
  analyzeMarsReferences,
  cancelMarsExternalToolSession,
  completeMarsExternalToolSession,
  deleteMarsReference,
  dispatchMarsExternalTool,
  getMarsAssetUrl,
  getMarsExternalToolSessions,
  getMarsExternalTools,
  getMarsFreeResources,
  getMarsReferences,
  getMarsResolveStatus,
  openMarsResolve,
  renderMarsCinematicEdit,
  uploadMarsReference,
  type ApiCinematicEditResult,
  type ApiExternalTool,
  type ApiExternalToolSession,
  type ApiFreeResource,
  type ApiReferenceAnalyzeResponse,
  type ApiReferenceMedia,
  type ApiResolveStatus,
} from '../api'

type StudioTab = 'tools' | 'cinema' | 'references' | 'resources'

export function StudioAndToolsPanel({
  apiState,
  emergencyStopped,
  onToast,
  onSpeak,
}: {
  apiState: 'checking' | 'connected' | 'offline'
  emergencyStopped: boolean
  onToast: (message: string) => void
  onSpeak: (text: string) => void
}) {
  const [tab, setTab] = useState<StudioTab>('tools')
  const [tools, setTools] = useState<ApiExternalTool[]>([])
  const [sessions, setSessions] = useState<ApiExternalToolSession[]>([])
  const [selectedToolId, setSelectedToolId] = useState('opencode')
  const [toolPrompt, setToolPrompt] = useState('')
  const [toolCwd, setToolCwd] = useState('')
  const [dispatchBusy, setDispatchBusy] = useState(false)

  const [resolveStatus, setResolveStatus] = useState<ApiResolveStatus | null>(null)
  const [references, setReferences] = useState<ApiReferenceMedia[]>([])
  const [selectedRefIds, setSelectedRefIds] = useState<string[]>([])
  const [refInstruction, setRefInstruction] = useState('')
  const [refMode, setRefMode] = useState<'analyze' | 'match_video_edit' | 'creative_direction' | 'task_plan'>('analyze')
  const [refTranscribe, setRefTranscribe] = useState(false)
  const [refBusy, setRefBusy] = useState(false)
  const [refResult, setRefResult] = useState<ApiReferenceAnalyzeResponse | null>(null)

  const [editTitle, setEditTitle] = useState('M.A.R.S Cinematic Cut')
  const [editGrade, setEditGrade] = useState<'teal_orange' | 'warm_film' | 'noir' | 'moody_cold' | 'vibrant_commercial' | 'clean_natural'>('teal_orange')
  const [editTransition, setEditTransition] = useState<'fade' | 'fadeblack' | 'wipeleft' | 'smoothleft' | 'circleopen' | 'cut'>('fade')
  const [editAspect, setEditAspect] = useState<'16:9' | '2.39:1' | '9:16' | '1:1'>('2.39:1')
  const [editGrain, setEditGrain] = useState(true)
  const [editVignette, setEditVignette] = useState(true)
  const [editOpenResolve, setEditOpenResolve] = useState(false)
  const [editAudioId, setEditAudioId] = useState('')
  const [editClipDuration, setEditClipDuration] = useState(4)
  const [editBusy, setEditBusy] = useState(false)
  const [editResult, setEditResult] = useState<ApiCinematicEditResult | null>(null)

  const [resources, setResources] = useState<ApiFreeResource[]>([])
  const [resourceFilter, setResourceFilter] = useState<string>('all')

  const refreshAll = () => {
    if (apiState !== 'connected') return
    void getMarsExternalTools().then(setTools).catch(() => undefined)
    void getMarsExternalToolSessions(30).then(setSessions).catch(() => undefined)
    void getMarsResolveStatus().then(setResolveStatus).catch(() => undefined)
    void getMarsReferences().then(setReferences).catch(() => undefined)
    void getMarsFreeResources().then(setResources).catch(() => undefined)
  }

  useEffect(() => {
    refreshAll()
  }, [apiState])

  // Live poll while any external CLI job is running.
  useEffect(() => {
    if (apiState !== 'connected') return
    if (!sessions.some((s) => s.status === 'running')) return
    const timer = window.setInterval(() => {
      void getMarsExternalToolSessions(30).then(setSessions).catch(() => undefined)
      void getMarsExternalTools().then(setTools).catch(() => undefined)
    }, 2000)
    return () => window.clearInterval(timer)
  }, [apiState, sessions])

  const submitDispatch = async (e: FormEvent) => {
    e.preventDefault()
    if (!toolPrompt.trim() || dispatchBusy || emergencyStopped) return
    setDispatchBusy(true)
    try {
      const session = await dispatchMarsExternalTool({
        tool_id: selectedToolId,
        prompt: toolPrompt.trim(),
        cwd: toolCwd.trim() || null,
        open_app: true,
      })
      setSessions((cur) => [session, ...cur])
      setToolPrompt('')
      onToast(`${session.tool_id}: ${session.summary}`)
    } catch (error) {
      onToast(error instanceof Error ? error.message : 'External tool dispatch failed.')
    } finally {
      setDispatchBusy(false)
    }
  }

  const handleUpload = async (event: ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(event.target.files ?? [])
    if (!files.length) return
    for (const file of files) {
      try {
        const rec = await uploadMarsReference(file)
        setReferences((cur) => [rec, ...cur])
        setSelectedRefIds((cur) => [...new Set([rec.id, ...cur])])
        onToast(`Uploaded ${rec.filename} (${rec.kind})`)
      } catch (error) {
        onToast(error instanceof Error ? error.message : `Failed to upload ${file.name}`)
      }
    }
    event.target.value = ''
  }

  const toggleRef = (id: string) => {
    setSelectedRefIds((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]))
  }

  const runReferenceAnalysis = async (e: FormEvent) => {
    e.preventDefault()
    if (!selectedRefIds.length || !refInstruction.trim() || refBusy || emergencyStopped) return
    setRefBusy(true)
    try {
      const res = await analyzeMarsReferences({
        reference_ids: selectedRefIds,
        instruction: refInstruction.trim(),
        mode: refMode,
        transcribe_audio: refTranscribe,
        render_title: editTitle || 'M.A.R.S Reference Edit',
        open_in_resolve: editOpenResolve,
      })
      setRefResult(res)
      if (res.rendered_edit) setEditResult(res.rendered_edit)
      onSpeak(res.summary.slice(0, 260))
      onToast(`Inspected ${res.frames_inspected} visual frames via ${res.provider}.`)
    } catch (error) {
      onToast(error instanceof Error ? error.message : 'Reference analysis failed.')
    } finally {
      setRefBusy(false)
    }
  }

  const runCinematicRender = async (e: FormEvent) => {
    e.preventDefault()
    const visualRefs = references.filter((r) => selectedRefIds.includes(r.id) && (r.kind === 'video' || r.kind === 'image'))
    if (!visualRefs.length || editBusy || emergencyStopped) {
      onToast('Upload and select at least one video or photo reference first.')
      return
    }
    const audioRef = references.find((r) => r.id === editAudioId)
    setEditBusy(true)
    try {
      const res = await renderMarsCinematicEdit({
        title: editTitle.trim() || 'M.A.R.S Cinematic Cut',
        clips: visualRefs.map((r, i) => ({
          source_path: r.storage_key,
          start_seconds: 0,
          duration_seconds: Math.max(1.5, Math.min(30, r.kind === 'video' ? (r.duration_seconds || editClipDuration) : editClipDuration)),
          ken_burns: i % 2 === 0 ? 'zoom_in' : 'pan_right',
          label: r.filename,
        })),
        grade: editGrade,
        use_resolve_lut: true,
        transition: editTransition,
        aspect_ratio: editAspect,
        film_grain: editGrain,
        vignette: editVignette,
        audio_path: audioRef?.storage_key ?? null,
        export_resolve_timeline: true,
        open_in_resolve: editOpenResolve,
      })
      setEditResult(res)
      onToast(`Rendered ${res.mp4_filename} (${res.duration_seconds}s) + DaVinci Resolve FCPXML/EDL!`)
    } catch (error) {
      onToast(error instanceof Error ? error.message : 'Cinematic render failed.')
    } finally {
      setEditBusy(false)
    }
  }

  const audioRefs = references.filter((r) => r.kind === 'audio')
  const filteredResources = resourceFilter === 'all' ? resources : resources.filter((r) => r.category === resourceFilter)

  return (
    <div className="screen studio-screen">
      <div className="page-heading">
        <div>
          <div className="eyebrow">STUDIO · TOOL SUPERVISOR · CINEMA · REFERENCES</div>
          <h1>Studio &amp; Tools</h1>
          <p>Dispatch and monitor ChatGPT, OpenCode, Codex, Claude Code, Antigravity, Framer, DaVinci Resolve, cinematic video edits, reference media analysis, and free connected resources.</p>
        </div>
        <button type="button" className="archive-project-button" onClick={refreshAll}>Refresh telemetry</button>
      </div>

      <div className="composer-mode-row" role="tablist" aria-label="Studio sections">
        <button type="button" role="tab" aria-selected={tab === 'tools'} className={'mode-pill' + (tab === 'tools' ? ' active' : '')} onClick={() => setTab('tools')}>
          <TerminalWindow size={13} /> External Tools ({tools.filter((t) => t.running_now).length} active)
        </button>
        <button type="button" role="tab" aria-selected={tab === 'cinema'} className={'mode-pill' + (tab === 'cinema' ? ' active' : '')} onClick={() => setTab('cinema')}>
          <FilmSlate size={13} /> Cinema &amp; Resolve
        </button>
        <button type="button" role="tab" aria-selected={tab === 'references'} className={'mode-pill' + (tab === 'references' ? ' active' : '')} onClick={() => setTab('references')}>
          <Eye size={13} /> Reference Analyzer ({references.length})
        </button>
        <button type="button" role="tab" aria-selected={tab === 'resources'} className={'mode-pill' + (tab === 'resources' ? ' active' : '')} onClick={() => setTab('resources')}>
          <Wrench size={13} /> Free Resources ({resources.filter((r) => r.installed_or_connected).length}/{resources.length})
        </button>
      </div>

      {tab === 'tools' && (
        <div className="ops-stack">
          <section className="content-section hud-panel">
            <div className="section-heading">
              <div>
                <h2>Dispatch &amp; monitor external tool</h2>
                <p>Headless CLIs stream live stdout/stderr and support PID cancel; desktop/web apps receive clipboard handoffs with live running telemetry.</p>
              </div>
            </div>
            <form className="studio-dispatch-form" onSubmit={(e) => void submitDispatch(e)}>
              <div className="studio-form-row">
                <select className="compact-select" aria-label="Target tool" value={selectedToolId} onChange={(e) => setSelectedToolId(e.target.value)}>
                  {tools.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.name} {t.available ? (t.running_now ? '● RUNNING' : '✓ ready') : '(not installed)'}
                    </option>
                  ))}
                </select>
                <input
                  value={toolCwd}
                  onChange={(e) => setToolCwd(e.target.value)}
                  placeholder="Optional working directory (defaults to M.A.R.S repo)"
                  aria-label="Working directory"
                />
              </div>
              <div className="memory-form">
                <input
                  value={toolPrompt}
                  onChange={(e) => setToolPrompt(e.target.value)}
                  placeholder="Task or brief to send to the selected tool…"
                  aria-label="External tool prompt"
                />
                <button type="submit" disabled={apiState !== 'connected' || !toolPrompt.trim() || dispatchBusy || emergencyStopped}>
                  <Play size={14} /> {dispatchBusy ? 'Sending…' : 'Dispatch'}
                </button>
              </div>
            </form>
          </section>

          <section className="content-section hud-panel">
            <h2>Detected tools &amp; live process state</h2>
            <div className="studio-tools-grid">
              {tools.map((t) => (
                <article className="ops-item" key={t.id}>
                  <div className="ops-item-top">
                    <strong>{t.name}</strong>
                    <span className={'hud-pill ' + (t.running_now ? 'ok' : t.available ? 'info' : 'warn')}>
                      {t.running_now ? `RUNNING (${t.running_pids.length})` : t.available ? t.mode : 'NOT INSTALLED'}
                    </span>
                  </div>
                  <p className="inspector-muted">{t.how_mars_communicates}</p>
                  <div className="studio-card-actions">
                    <button type="button" className="archive-project-button" disabled={!t.available} onClick={() => setSelectedToolId(t.id)}>
                      Select
                    </button>
                    {t.official_url && (
                      <a className="archive-project-button" href={t.official_url} target="_blank" rel="noreferrer">
                        <ArrowSquareOut size={12} /> Docs
                      </a>
                    )}
                  </div>
                </article>
              ))}
            </div>
          </section>

          {sessions.length > 0 && (
            <section className="content-section hud-panel">
              <h2>Monitored tool sessions</h2>
              <div className="ops-stack">
                {sessions.slice(0, 10).map((s) => (
                  <article className="ops-item" key={s.id}>
                    <div className="ops-item-top">
                      <strong>{s.tool_id} · {s.id}</strong>
                      <span className={'hud-pill ' + (s.status === 'running' ? 'ok' : s.status === 'failed' ? 'warn' : 'info')}>
                        {s.status.toUpperCase()}{s.pid ? ` · PID ${s.pid}` : ''}
                      </span>
                    </div>
                    <p>{s.prompt}</p>
                    <small>{s.summary}</small>
                    {s.stdout_tail && <pre className="node-output">{s.stdout_tail.slice(-800)}</pre>}
                    {s.stderr_tail && <pre className="node-output">{s.stderr_tail.slice(-500)}</pre>}
                    <div className="studio-card-actions">
                      {s.status === 'running' && (
                        <button type="button" className="emergency-stop-btn" onClick={() => void cancelMarsExternalToolSession(s.id).then(refreshAll)}>
                          <Stop size={12} /> Cancel PID
                        </button>
                      )}
                      {s.status === 'awaiting_user' && (
                        <button type="button" className="inspect-task-btn" onClick={() => void completeMarsExternalToolSession(s.id, 'Completed by user.').then(refreshAll)}>
                          <CheckCircle size={12} /> Mark complete
                        </button>
                      )}
                    </div>
                  </article>
                ))}
              </div>
            </section>
          )}
        </div>
      )}

      {(tab === 'cinema' || tab === 'references') && (
        <section className="content-section hud-panel">
          <div className="section-heading">
            <div>
              <h2>Reference media vault (videos, photos, audio &amp; docs)</h2>
              <p>Upload any clip, photo, song, or brief. Select items below for multimodal inspection or cinematic video rendering.</p>
            </div>
            <label className="inspect-task-btn studio-upload-label">
              <UploadSimple size={14} /> Upload media
              <input type="file" multiple accept="video/*,image/*,audio/*,.txt,.md,.csv,.json,.pdf" onChange={(e) => void handleUpload(e)} hidden />
            </label>
          </div>
          {references.length === 0 ? (
            <p className="inspector-muted">No reference files uploaded yet. Click <strong>Upload media</strong> to add clips, photos, audio, or notes.</p>
          ) : (
            <div className="studio-tools-grid">
              {references.map((r) => {
                const checked = selectedRefIds.includes(r.id)
                return (
                  <article className={'ops-item' + (checked ? ' studio-selected' : '')} key={r.id}>
                    <div className="ops-item-top">
                      <label className="composer-check">
                        <input type="checkbox" checked={checked} onChange={() => toggleRef(r.id)} />
                        <strong>{r.filename}</strong>
                      </label>
                      <button type="button" className="archive-project-button" aria-label={`Delete ${r.filename}`} onClick={() => void deleteMarsReference(r.id).then(() => { setReferences((c) => c.filter((x) => x.id !== r.id)); setSelectedRefIds((c) => c.filter((x) => x !== r.id)) })}>
                        <Trash size={12} />
                      </button>
                    </div>
                    <small>{r.kind.toUpperCase()} · {Math.round(r.size_bytes / 1024)} KB{r.duration_seconds ? ` · ${r.duration_seconds}s` : ''}{r.width && r.height ? ` · ${r.width}×${r.height}` : ''}</small>
                  </article>
                )
              })}
            </div>
          )}
        </section>
      )}

      {tab === 'cinema' && (
        <div className="ops-stack">
          <section className="content-section hud-panel">
            <div className="section-heading">
              <div>
                <h2>DaVinci Resolve &amp; FFmpeg 8.1.1 Cinematic Engine</h2>
                <p>{resolveStatus?.workflow_note ?? 'Checking DaVinci Resolve status…'}</p>
              </div>
              {resolveStatus?.installed && (
                <button type="button" className="inspect-task-btn" onClick={() => void openMarsResolve().then(() => onToast('Launched DaVinci Resolve.'))}>
                  Open DaVinci Resolve {resolveStatus.version ?? ''}
                </button>
              )}
            </div>
            <div className="skydive-telemetry-bar">
              <span className={'hud-pill ' + (resolveStatus?.installed ? 'ok' : 'warn')}>
                Resolve: {resolveStatus?.installed ? `v${resolveStatus.version}` : 'Not installed'}
              </span>
              <span className="hud-pill info">Film LUTs: {resolveStatus?.lut_count ?? 0}</span>
              <span className="hud-pill info">Scripting API: {resolveStatus?.external_scripting_available ? 'STUDIO LIVE' : 'FCPXML/EDL BRIDGE'}</span>
            </div>

            <form className="studio-dispatch-form" onSubmit={(e) => void runCinematicRender(e)}>
              <div className="studio-form-row">
                <input value={editTitle} onChange={(e) => setEditTitle(e.target.value)} placeholder="Edit title" aria-label="Edit title" />
                <select className="compact-select" aria-label="Color grade" value={editGrade} onChange={(e) => setEditGrade(e.target.value as typeof editGrade)}>
                  <option value="teal_orange">Teal &amp; Orange (Blockbuster)</option>
                  <option value="warm_film">Warm Film (Kodak 2383 LUT)</option>
                  <option value="moody_cold">Moody Cold (Fujifilm 3513DI LUT)</option>
                  <option value="noir">Film Noir (Monochrome)</option>
                  <option value="vibrant_commercial">Vibrant Commercial</option>
                  <option value="clean_natural">Clean Natural</option>
                </select>
                <select className="compact-select" aria-label="Transition" value={editTransition} onChange={(e) => setEditTransition(e.target.value as typeof editTransition)}>
                  <option value="fade">Crossfade</option>
                  <option value="fadeblack">Dip to Black</option>
                  <option value="smoothleft">Smooth Slide</option>
                  <option value="wipeleft">Cinema Wipe</option>
                  <option value="circleopen">Iris Open</option>
                  <option value="cut">Hard Cut</option>
                </select>
                <select className="compact-select" aria-label="Aspect ratio" value={editAspect} onChange={(e) => setEditAspect(e.target.value as typeof editAspect)}>
                  <option value="2.39:1">2.39:1 Anamorphic Scope</option>
                  <option value="16:9">16:9 Widescreen</option>
                  <option value="9:16">9:16 Vertical Reels</option>
                  <option value="1:1">1:1 Square</option>
                </select>
              </div>
              <div className="studio-form-row">
                <select className="compact-select" aria-label="Background audio" value={editAudioId} onChange={(e) => setEditAudioId(e.target.value)}>
                  <option value="">No background audio</option>
                  {audioRefs.map((a) => <option key={a.id} value={a.id}>{a.filename}</option>)}
                </select>
                <label className="composer-check">
                  <span>Photo sec:</span>
                  <input type="number" min={1.5} max={15} step={0.5} value={editClipDuration} onChange={(e) => setEditClipDuration(Number(e.target.value) || 4)} style={{ width: '64px' }} />
                </label>
                <label className="composer-check"><input type="checkbox" checked={editGrain} onChange={(e) => setEditGrain(e.currentTarget.checked)} /><span>Film grain</span></label>
                <label className="composer-check"><input type="checkbox" checked={editVignette} onChange={(e) => setEditVignette(e.currentTarget.checked)} /><span>Vignette</span></label>
                <label className="composer-check"><input type="checkbox" checked={editOpenResolve} onChange={(e) => setEditOpenResolve(e.currentTarget.checked)} /><span>Open in Resolve</span></label>
                <button type="submit" className="inspector-primary-btn" disabled={apiState !== 'connected' || editBusy || emergencyStopped}>
                  <FilmSlate size={14} /> {editBusy ? 'Rendering…' : 'Render cinematic MP4 + FCPXML'}
                </button>
              </div>
            </form>
          </section>

          {editResult && (
            <section className="content-section hud-panel">
              <div className="ops-item-top">
                <h2>{editResult.title} · {editResult.duration_seconds}s</h2>
                <span className="hud-pill ok">{editResult.lut_used ?? editResult.grade_applied} · {editResult.aspect_ratio}</span>
              </div>
              <video src={getMarsAssetUrl(editResult.mp4_asset_id)} controls style={{ width: '100%', maxHeight: '420px', borderRadius: '10px', marginTop: '10px' }} />
              <div className="studio-card-actions" style={{ marginTop: '10px' }}>
                <a className="inspect-task-btn" href={getMarsAssetUrl(editResult.mp4_asset_id)} download={editResult.mp4_filename}><DownloadSimple size={13} /> MP4</a>
                {editResult.fcpxml_asset_id && <a className="archive-project-button" href={getMarsAssetUrl(editResult.fcpxml_asset_id)} download={editResult.fcpxml_filename ?? undefined}><DownloadSimple size={13} /> DaVinci .FCPXML</a>}
                {editResult.edl_asset_id && <a className="archive-project-button" href={getMarsAssetUrl(editResult.edl_asset_id)} download={editResult.edl_filename ?? undefined}><DownloadSimple size={13} /> .EDL</a>}
              </div>
              <p className="inspector-muted" style={{ marginTop: '8px' }}>{editResult.resolve_script_note}</p>
            </section>
          )}
        </div>
      )}

      {tab === 'references' && (
        <div className="ops-stack">
          <section className="content-section hud-panel">
            <h2>Analyze references &amp; deliver request</h2>
            <p className="inspector-muted">M.A.R.S extracts evenly spaced keyframes from videos, normalizes reference photos, reads notes/documents, optionally runs Whisper transcription, and delivers your request — including rendering a style-matched cinematic cut.</p>
            <form className="studio-dispatch-form" onSubmit={(e) => void runReferenceAnalysis(e)}>
              <div className="studio-form-row">
                <select className="compact-select" aria-label="Delivery mode" value={refMode} onChange={(e) => setRefMode(e.target.value as typeof refMode)}>
                  <option value="analyze">Deep Analysis &amp; Breakdown</option>
                  <option value="match_video_edit">Edit Video Matching Reference Style (MP4 + FCPXML)</option>
                  <option value="creative_direction">Creative / Shot-List Direction</option>
                  <option value="task_plan">Step-by-Step Execution Plan</option>
                </select>
                <label className="composer-check">
                  <input type="checkbox" checked={refTranscribe} onChange={(e) => setRefTranscribe(e.currentTarget.checked)} />
                  <span>Transcribe audio (Whisper)</span>
                </label>
              </div>
              <div className="memory-form">
                <input
                  value={refInstruction}
                  onChange={(e) => setRefInstruction(e.target.value)}
                  placeholder="Describe what you want M.A.R.S to deliver from the selected videos/photos/docs…"
                  aria-label="Reference delivery instruction"
                />
                <button type="submit" disabled={apiState !== 'connected' || !selectedRefIds.length || !refInstruction.trim() || refBusy || emergencyStopped}>
                  <Sparkle size={14} /> {refBusy ? 'Analyzing…' : 'Inspect & deliver'}
                </button>
              </div>
            </form>
          </section>

          {refResult && (
            <section className="content-section hud-panel">
              <div className="ops-item-top">
                <h2>Delivered analysis</h2>
                <span className="hud-pill ok">{refResult.frames_inspected} frames · {refResult.provider}</span>
              </div>
              <p className="inspector-lead">{refResult.summary}</p>
              <p className="inspector-muted"><strong>Style &amp; pacing:</strong> {refResult.pacing_and_style}</p>
              <ul className="gap-list">
                {refResult.visual_observations.map((obs, i) => <li className="gap-row" key={i}><p>{obs}</p></li>)}
              </ul>
              <pre className="node-output">{refResult.delivered_output}</pre>
            </section>
          )}
        </div>
      )}

      {tab === 'resources' && (
        <section className="content-section hud-panel">
          <div className="section-heading">
            <div>
              <h2>Free resources &amp; integrations directory</h2>
              <p>Live-checked against this MacBook Air M4.</p>
            </div>
            <select className="compact-select" aria-label="Filter category" value={resourceFilter} onChange={(e) => setResourceFilter(e.target.value)}>
              <option value="all">All categories</option>
              <option value="ai_models">AI Models</option>
              <option value="coding_agents">Coding Agents</option>
              <option value="video_audio">Video &amp; Audio</option>
              <option value="design_web">Design &amp; Web</option>
              <option value="research_data">Research &amp; Docs</option>
              <option value="automation_knowledge">Automation &amp; Knowledge</option>
            </select>
          </div>
          <div className="studio-tools-grid">
            {filteredResources.map((r) => (
              <article className="ops-item" key={r.id}>
                <div className="ops-item-top">
                  <strong>{r.name}</strong>
                  <span className={'hud-pill ' + (r.installed_or_connected ? 'ok' : 'warn')}>
                    {r.installed_or_connected ? 'READY' : 'AVAILABLE'}
                  </span>
                </div>
                <p>{r.what_it_unlocks}</p>
                <small><strong>Cost:</strong> {r.cost} · <strong>Status:</strong> {r.detected_note}</small>
                <small><strong>Setup:</strong> {r.setup_steps}</small>
                <div className="studio-card-actions">
                  <a className="archive-project-button" href={r.official_url} target="_blank" rel="noreferrer">
                    <ArrowSquareOut size={12} /> Official site
                  </a>
                </div>
              </article>
            ))}
          </div>
        </section>
      )}
    </div>
  )
}

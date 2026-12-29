import { useEffect, useState, type FormEvent } from 'react'
import {
  ArrowRight,
  Cpu,
  DownloadSimple,
  MagnifyingGlass,
  Play,
  Plus,
  Sparkle,
  SpeakerHigh,
  Trash,
  Wrench,
} from '@phosphor-icons/react'
import {
  createMarsCodingWorkspace,
  createMarsCreativeBrief,
  createMarsResearchReport,
  deleteMarsCodingWorkspace,
  deleteMarsMcpServer,
  getMarsAgentManifests,
  getMarsAssetUrl,
  getMarsAssets,
  getMarsCodingAdapters,
  getMarsCodingWorkspaces,
  getMarsCreativeBriefs,
  getMarsExtensionCatalog,
  getMarsExtensionProposals,
  getMarsIntegrationRegistry,
  getMarsMcpServers,
  getMarsMorningBriefing,
  getMarsResearchReports,
  getMarsToolCalls,
  getMarsTools,
  proposeMarsExtension,
  registerMarsMcpServer,
  removeMarsExtensionProposal,
  searchMarsKnowledge,
  syncMarsMcpServer,
  verifyMarsExtensionProposal,
  type ApiAgentManifest,
  type ApiCodingAdapter,
  type ApiCodingWorkspace,
  type ApiConnectorInfo,
  type ApiCreativeBrief,
  type ApiExtensionCatalogEntry,
  type ApiExtensionProposal,
  type ApiGeneratedAsset,
  type ApiMcpServer,
  type ApiMetrics,
  type ApiMorningBriefing,
  type ApiProject,
  type ApiResearchFinding,
  type ApiToolCall,
  type ApiToolDefinition,
  type RiskLevel,
} from '../api'

export function MorningBriefingCard({
  apiState,
  metrics,
  onSpeakText,
  onToast,
}: {
  apiState: 'checking' | 'connected' | 'offline'
  metrics: ApiMetrics | null
  onSpeakText: (text: string) => void
  onToast: (message: string) => void
}) {
  const [briefing, setBriefing] = useState<ApiMorningBriefing | null>(null)
  const [loading, setLoading] = useState(false)

  const runBriefing = async (speak: boolean) => {
    if (apiState !== 'connected' || loading) return
    setLoading(true)
    try {
      const result = await getMarsMorningBriefing()
      setBriefing(result)
      if (speak) onSpeakText(result.spoken_text)
    } catch (error) {
      onToast(error instanceof Error ? error.message : 'Could not generate morning briefing.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <section className="content-section briefing-panel">
      <div className="section-heading">
        <div>
          <h2>Executive briefing & metrics</h2>
          <p>Live operational digest in M.A.R.S British JARVIS voice cadence</p>
        </div>
        <div className="briefing-actions">
          <button
            type="button"
            className="archive-project-button"
            disabled={apiState !== 'connected' || loading}
            onClick={() => void runBriefing(false)}
          >
            {loading ? 'Preparing…' : 'Prepare briefing'}
          </button>
          <button
            type="button"
            className="inspect-task-btn"
            disabled={apiState !== 'connected' || loading}
            onClick={() => void runBriefing(true)}
          >
            <SpeakerHigh size={13} /> Speak briefing
          </button>
        </div>
      </div>
      {briefing && (
        <p className="briefing-copy">
          “{briefing.spoken_text}” <small>· {briefing.provider}</small>
        </p>
      )}
      {metrics && (
        <div className="metrics-strip">
          <div><strong>{metrics.agent_runs.succeeded}/{metrics.agent_runs.total}</strong><span>Agent runs ok</span></div>
          <div><strong>{metrics.tool_calls.succeeded}/{metrics.tool_calls.total}</strong><span>Tool calls ok</span></div>
          <div><strong>{metrics.tool_calls.blocked}</strong><span>Policy blocked</span></div>
          <div><strong>{metrics.knowledge.research_reports}</strong><span>Research reports</span></div>
          <div><strong>{metrics.knowledge.creative_briefs}</strong><span>Creative briefs</span></div>
          <div><strong>{metrics.knowledge.generated_assets}</strong><span>Assets</span></div>
        </div>
      )}
    </section>
  )
}

export function ResearchCreativeAssetsPanel({
  apiState,
  projects,
  onToast,
}: {
  apiState: 'checking' | 'connected' | 'offline'
  projects: ApiProject[]
  onToast: (message: string) => void
}) {
  const [researchQuery, setResearchQuery] = useState('')
  const [creativePrompt, setCreativePrompt] = useState('')
  const [searchQuery, setSearchQuery] = useState('')
  const [projectId, setProjectId] = useState('')
  const [reports, setReports] = useState<ApiResearchFinding[]>([])
  const [briefs, setBriefs] = useState<ApiCreativeBrief[]>([])
  const [assets, setAssets] = useState<ApiGeneratedAsset[]>([])
  const [searchResults, setSearchResults] = useState<Array<{ doc_id: string; kind: string; title: string; snippet: string }>>([])
  const [busyResearch, setBusyResearch] = useState(false)
  const [busyCreative, setBusyCreative] = useState(false)

  useEffect(() => {
    if (apiState !== 'connected') return
    void Promise.all([
      getMarsResearchReports().catch(() => []),
      getMarsCreativeBriefs().catch(() => []),
      getMarsAssets().catch(() => []),
    ]).then(([r, b, a]) => {
      setReports(r)
      setBriefs(b)
      setAssets(a)
    })
  }, [apiState])

  const submitResearch = async (event: FormEvent) => {
    event.preventDefault()
    if (!researchQuery.trim() || busyResearch) return
    setBusyResearch(true)
    try {
      const finding = await createMarsResearchReport(researchQuery.trim(), projectId || null)
      setReports((current) => [finding, ...current])
      setResearchQuery('')
      onToast(`Research report saved (${finding.sources.length} sources, ${finding.verified_citations.length} verified citations).`)
    } catch (error) {
      onToast(error instanceof Error ? error.message : 'Research report failed.')
    } finally {
      setBusyResearch(false)
    }
  }

  const submitCreative = async (event: FormEvent) => {
    event.preventDefault()
    if (!creativePrompt.trim() || busyCreative) return
    setBusyCreative(true)
    try {
      const brief = await createMarsCreativeBrief(creativePrompt.trim(), projectId || null)
      setBriefs((current) => [brief, ...current])
      setCreativePrompt('')
      void getMarsAssets().then(setAssets).catch(() => undefined)
      onToast(`Creative brief "${brief.title}" created with an original SVG concept.`)
    } catch (error) {
      onToast(error instanceof Error ? error.message : 'Creative brief failed.')
    } finally {
      setBusyCreative(false)
    }
  }

  const submitSearch = async (event: FormEvent) => {
    event.preventDefault()
    if (!searchQuery.trim()) return
    try {
      const res = await searchMarsKnowledge(searchQuery.trim())
      setSearchResults(res.results)
    } catch {
      onToast('Knowledge search failed.')
    }
  }

  return (
    <div className="ops-stack">
      <section className="content-section ops-card">
        <div className="section-heading">
          <div><h2>Knowledge search (SQLite FTS5)</h2><p>Search preferences, project memories, research reports, and creative briefs offline</p></div>
        </div>
        <form className="memory-form" onSubmit={(e) => void submitSearch(e)}>
          <input value={searchQuery} onChange={(e) => setSearchQuery(e.currentTarget.value)} placeholder="Search local knowledge…" aria-label="Search local knowledge" />
          <button type="submit" disabled={apiState !== 'connected' || !searchQuery.trim()}><MagnifyingGlass size={14} />Search</button>
        </form>
        {searchResults.length > 0 && (
          <ul className="gap-list">
            {searchResults.map((row) => (
              <li className="gap-row" key={`${row.kind}-${row.doc_id}`}>
                <div className="gap-row-top"><strong>{row.title}</strong><span className="intent-chip muted">{row.kind}</span></div>
                <p>{row.snippet}</p>
              </li>
            ))}
          </ul>
        )}
      </section>

      <div className="ops-two-col">
        <section className="content-section ops-card">
          <div className="section-heading">
            <div><h2>Research intelligence</h2><p>arXiv + Crossref retrieval with citation validation</p></div>
            <select className="compact-select" aria-label="Research project scope" value={projectId} onChange={(e) => setProjectId(e.currentTarget.value)}>
              <option value="">All projects</option>
              {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </div>
          <form className="memory-form" onSubmit={(e) => void submitResearch(e)}>
            <input value={researchQuery} onChange={(e) => setResearchQuery(e.currentTarget.value)} placeholder="Research topic, e.g. agentic AI security" aria-label="Research topic" />
            <button type="submit" disabled={apiState !== 'connected' || !researchQuery.trim() || busyResearch}>
              {busyResearch ? 'Researching…' : 'Research'}
            </button>
          </form>
          {reports.slice(0, 4).map((report) => (
            <article className="ops-item" key={report.id}>
              <div className="ops-item-top">
                <strong>{report.title}</strong>
                <span className="plan-pill">{report.verified_citations.length} verified</span>
              </div>
              <p className="ops-pre">{report.summary_markdown.slice(0, 380)}{report.summary_markdown.length > 380 ? '…' : ''}</p>
              <small>{report.sources.length} sources · {report.unverified_citations.length} unverified · {report.provider}</small>
            </article>
          ))}
        </section>

        <section className="content-section ops-card">
          <div className="section-heading">
            <div><h2>Creative intelligence</h2><p>Structured creative briefs and original SVG concepts</p></div>
          </div>
          <form className="memory-form" onSubmit={(e) => void submitCreative(e)}>
            <input value={creativePrompt} onChange={(e) => setCreativePrompt(e.currentTarget.value)} placeholder="Describe a brand, site, or montage concept…" aria-label="Creative brief prompt" />
            <button type="submit" disabled={apiState !== 'connected' || !creativePrompt.trim() || busyCreative}>
              <Sparkle size={14} />{busyCreative ? 'Creating…' : 'Create brief'}
            </button>
          </form>
          {briefs.slice(0, 4).map((item) => (
            <article className="ops-item" key={item.id}>
              <div className="ops-item-top">
                <strong>{item.title}</strong>
                {item.asset_id && (
                  <a className="archive-project-button" href={getMarsAssetUrl(item.asset_id)} target="_blank" rel="noreferrer">
                    <DownloadSimple size={12} /> SVG
                  </a>
                )}
              </div>
              <p>{item.brief.concept_summary}</p>
              <small>Palette: {(item.brief.palette ?? []).slice(0, 4).join(' · ')}</small>
            </article>
          ))}
        </section>
      </div>

      {assets.length > 0 && (
        <section className="content-section ops-card">
          <div className="section-heading">
            <div><h2>Generated assets</h2><p>SVG concepts, FFmpeg thumbnails, MP4 montage previews, and JARVIS voice WAV clips</p></div>
            <span className="soft-count">{assets.length}</span>
          </div>
          <div className="assets-grid">
            {assets.slice(0, 8).map((asset) => (
              <div className="asset-card" key={asset.id}>
                {asset.media_type === 'image/svg+xml' || asset.media_type === 'image/jpeg' ? (
                  <img src={getMarsAssetUrl(asset.id)} alt={asset.description} />
                ) : asset.media_type === 'video/mp4' ? (
                  <video src={getMarsAssetUrl(asset.id)} controls preload="metadata" />
                ) : asset.media_type.startsWith('audio/') ? (
                  <audio src={getMarsAssetUrl(asset.id)} controls preload="metadata" />
                ) : null}
                <div className="asset-meta">
                  <strong>{asset.filename}</strong>
                  <a href={getMarsAssetUrl(asset.id)} download={asset.filename}>Download</a>
                </div>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  )
}

export function ToolsAndAgentsPanel({
  apiState,
  onToast,
}: {
  apiState: 'checking' | 'connected' | 'offline'
  onToast: (message: string) => void
}) {
  const [agents, setAgents] = useState<ApiAgentManifest[]>([])
  const [adapters, setAdapters] = useState<ApiCodingAdapter[]>([])
  const [workspaces, setWorkspaces] = useState<ApiCodingWorkspace[]>([])
  const [tools, setTools] = useState<ApiToolDefinition[]>([])
  const [calls, setCalls] = useState<ApiToolCall[]>([])
  const [wtPrompt, setWtPrompt] = useState('')

  const reload = () => {
    if (apiState !== 'connected') return
    void Promise.all([
      getMarsAgentManifests().catch(() => []),
      getMarsCodingAdapters().catch(() => []),
      getMarsCodingWorkspaces().catch(() => []),
      getMarsTools().catch(() => []),
      getMarsToolCalls(20).catch(() => []),
    ]).then(([a, ad, ws, t, c]) => {
      setAgents(a)
      setAdapters(ad)
      setWorkspaces(ws)
      setTools(t)
      setCalls(c)
    })
  }

  useEffect(() => { reload() }, [apiState])

  const createWorktree = async (e: FormEvent) => {
    e.preventDefault()
    if (!wtPrompt.trim()) return
    try {
      const ws = await createMarsCodingWorkspace(wtPrompt.trim())
      setWorkspaces((cur) => [ws, ...cur])
      setWtPrompt('')
      onToast(`Isolated Git worktree ${ws.id} created on branch ${ws.branch}.`)
    } catch (error) {
      onToast(error instanceof Error ? error.message : 'Could not create worktree.')
    }
  }

  const removeWs = async (id: string) => {
    try {
      await deleteMarsCodingWorkspace(id)
      setWorkspaces((cur) => cur.map((w) => w.id === id ? { ...w, status: 'removed' } : w))
      onToast('Isolated Git worktree removed.')
    } catch {
      onToast('Could not remove worktree.')
    }
  }

  return (
    <div className="ops-stack">
      <section className="content-section ops-card">
        <div className="section-heading">
          <div><h2>Specialist agents</h2><p>Eight logical roles with explicit autonomous risk ceilings and tool allowlists</p></div>
          <span className="soft-count">{agents.length}</span>
        </div>
        <div className="ops-grid">
          {agents.map((agent) => (
            <article className="ops-item" key={agent.id}>
              <div className="ops-item-top">
                <strong>{agent.name}</strong>
                <span className={'risk-badge risk-' + agent.max_risk_autonomous.toLowerCase()}>Max {agent.max_risk_autonomous}</span>
              </div>
              <p>{agent.description}</p>
              <small>Tools: {agent.allowed_tools.join(', ') || 'none'} · {agent.model_profile}</small>
            </article>
          ))}
        </div>
      </section>

      <section className="content-section ops-card">
        <div className="section-heading">
          <div><h2>Coding-agent orchestrator</h2><p>Isolated Git worktrees prevent agents from modifying the same working tree</p></div>
        </div>
        <div className="adapter-row">
          {adapters.map((a) => (
            <span className={'intent-chip' + (a.installed ? '' : ' muted')} key={a.id}>
              {a.name}: {a.installed ? 'installed' : 'missing'}
            </span>
          ))}
        </div>
        <form className="memory-form" onSubmit={(e) => void createWorktree(e)}>
          <input value={wtPrompt} onChange={(e) => setWtPrompt(e.currentTarget.value)} placeholder="Objective for an isolated Git worktree branch…" aria-label="Coding worktree objective" />
          <button type="submit" disabled={apiState !== 'connected' || !wtPrompt.trim()}><Plus size={14} />New worktree</button>
        </form>
        {workspaces.filter((w) => w.status === 'ready').map((ws) => (
          <div className="ops-item-row" key={ws.id}>
            <div><strong>{ws.branch}</strong><small>{ws.prompt}</small></div>
            <button type="button" className="archive-project-button" onClick={() => void removeWs(ws.id)}><Trash size={12} /> Remove</button>
          </div>
        ))}
      </section>

      <section className="content-section ops-card">
        <div className="section-heading">
          <div><h2>Tool Broker ({tools.length} registered)</h2><p>Every built-in and MCP tool call passes through policy checks and audit logging</p></div>
          <button type="button" className="archive-project-button" onClick={reload}>Refresh</button>
        </div>
        <div className="tool-list">
          {tools.map((tool) => (
            <div className="tool-row" key={tool.name}>
              <div><code>{tool.name}</code><small>{tool.connector_id} · {tool.source}</small></div>
              <p>{tool.description}</p>
              <span className={'risk-badge risk-' + tool.risk_level.toLowerCase()}>{tool.risk_level}</span>
            </div>
          ))}
        </div>
        {calls.length > 0 && (
          <details className="approval-history">
            <summary>Recent Tool Broker calls ({calls.length})</summary>
            {calls.slice(0, 12).map((call) => (
              <div className="approval-resolved" key={call.id}>
                <div><strong>{call.tool_name}</strong><span>{call.status} · {call.duration_ms} ms{call.error ? ` · ${call.error}` : ''}</span></div>
                <b className={call.status === 'succeeded' ? 'approved' : 'rejected'}>{call.risk_level}</b>
              </div>
            ))}
          </details>
        )}
      </section>
    </div>
  )
}

export function ExtensionsAndMcpPanel({
  apiState,
  onRefreshApprovals,
  onToast,
}: {
  apiState: 'checking' | 'connected' | 'offline'
  onRefreshApprovals: () => void
  onToast: (message: string) => void
}) {
  const [connectors, setConnectors] = useState<ApiConnectorInfo[]>([])
  const [extensions, setExtensions] = useState<ApiExtensionCatalogEntry[]>([])
  const [proposals, setProposals] = useState<ApiExtensionProposal[]>([])
  const [mcpServers, setMcpServers] = useState<ApiMcpServer[]>([])
  const [mcpName, setMcpName] = useState('')
  const [mcpCmd, setMcpCmd] = useState('')
  const [mcpArgs, setMcpArgs] = useState('')
  const [mcpRisk, setMcpRisk] = useState<RiskLevel>('R2')

  const reload = () => {
    if (apiState !== 'connected') return
    void Promise.all([
      getMarsIntegrationRegistry().catch(() => []),
      getMarsExtensionCatalog().catch(() => []),
      getMarsExtensionProposals().catch(() => []),
      getMarsMcpServers().catch(() => []),
    ]).then(([c, e, p, m]) => {
      setConnectors(c)
      setExtensions(e)
      setProposals(p)
      setMcpServers(m)
    })
  }

  useEffect(() => { reload() }, [apiState])

  const propose = async (extId: string) => {
    try {
      const prop = await proposeMarsExtension(extId)
      setProposals((cur) => [prop, ...cur])
      onRefreshApprovals()
      onToast(`Extension proposal created for ${prop.name}. Approve it in Activity → Approval Inbox.`)
    } catch (error) {
      onToast(error instanceof Error ? error.message : 'Proposal failed.')
    }
  }

  const verify = async (id: string) => {
    try {
      const updated = await verifyMarsExtensionProposal(id)
      setProposals((cur) => cur.map((p) => p.id === updated.id ? updated : p))
      onToast(`Verification result: ${updated.status}${updated.detected_version ? ` (${updated.detected_version})` : ''}.`)
    } catch (error) {
      onToast(error instanceof Error ? error.message : 'Verify failed.')
    }
  }

  const removeProp = async (id: string) => {
    try {
      const updated = await removeMarsExtensionProposal(id)
      setProposals((cur) => cur.map((p) => p.id === updated.id ? updated : p))
    } catch {
      onToast('Could not remove proposal.')
    }
  }

  const addMcp = async (e: FormEvent) => {
    e.preventDefault()
    if (!mcpName.trim() || !mcpCmd.trim()) return
    try {
      const args = mcpArgs.trim() ? mcpArgs.trim().split(/\s+/) : []
      const srv = await registerMarsMcpServer({ name: mcpName.trim(), command: mcpCmd.trim(), args, default_risk_level: mcpRisk })
      setMcpServers((cur) => [srv, ...cur])
      setMcpName('')
      setMcpCmd('')
      setMcpArgs('')
      onToast(`Registered MCP server ${srv.name}. Click Sync to discover tools.`)
    } catch (error) {
      onToast(error instanceof Error ? error.message : 'Could not register MCP server.')
    }
  }

  const syncMcp = async (id: string) => {
    try {
      const updated = await syncMarsMcpServer(id)
      setMcpServers((cur) => cur.map((s) => s.id === updated.id ? updated : s))
      onToast(updated.status === 'connected' ? `Synced ${updated.tools_count} MCP tool(s) into the Tool Broker.` : `Sync failed: ${updated.last_error}`)
    } catch {
      onToast('MCP sync failed.')
    }
  }

  const deleteMcp = async (id: string) => {
    try {
      await deleteMarsMcpServer(id)
      setMcpServers((cur) => cur.filter((s) => s.id !== id))
    } catch {
      onToast('Could not remove MCP server.')
    }
  }

  return (
    <div className="ops-stack">
      <section className="content-section ops-card">
        <div className="section-heading">
          <div><h2>Active integration registry</h2><p>Built-in sandboxed local adapters and configured external connectors</p></div>
          <span className="soft-count">{connectors.filter((c) => c.status === 'connected').length} live</span>
        </div>
        <div className="ops-grid">
          {connectors.map((conn) => (
            <article className="ops-item" key={conn.id}>
              <div className="ops-item-top">
                <strong>{conn.name}</strong>
                <span className={'gap-status-badge ' + (conn.status === 'connected' ? 'satisfied' : 'disconnected')}>{conn.status.replaceAll('_', ' ')}</span>
              </div>
              <p>{conn.detail}</p>
              <small>Risk {conn.risk_level} · {conn.tools.length ? conn.tools.join(', ') : 'No tools registered'}</small>
            </article>
          ))}
        </div>
      </section>

      <section className="content-section ops-card">
        <div className="section-heading">
          <div><h2>Extension Manager</h2><p>Verified open-source catalog (DISCOVER → PROPOSE → APPROVE → VERIFY)</p></div>
        </div>
        <div className="ops-grid">
          {extensions.map((ext) => (
            <article className="ops-item" key={ext.id}>
              <div className="ops-item-top">
                <strong><Wrench size={13} /> {ext.name}</strong>
                <span className={'intent-chip' + (ext.installed_locally ? '' : ' muted')}>{ext.installed_locally ? 'installed' : 'missing'}</span>
              </div>
              <p>{ext.security_notes}</p>
              <small>{ext.license} · ~{ext.disk_estimate_mb} MB · <code>{ext.install_command}</code></small>
              <div className="ops-item-actions">
                <button type="button" className="archive-project-button" disabled={apiState !== 'connected'} onClick={() => void propose(ext.id)}>
                  Propose <ArrowRight size={11} />
                </button>
              </div>
            </article>
          ))}
        </div>
        {proposals.length > 0 && (
          <div className="proposal-list">
            {proposals.map((prop) => (
              <div className="ops-item-row" key={prop.id}>
                <div><strong>{prop.name}</strong><small>{prop.status.replaceAll('_', ' ')}{prop.detected_version ? ` · ${prop.detected_version}` : ''}</small></div>
                <div className="ops-row-btns">
                  {prop.status === 'proposed' && <button type="button" className="inspect-task-btn" onClick={() => void verify(prop.id)}>Verify after approval</button>}
                  {prop.status !== 'removed' && <button type="button" className="archive-project-button" onClick={() => void removeProp(prop.id)}>Remove</button>}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="content-section ops-card">
        <div className="section-heading">
          <div><h2>MCP stdio servers</h2><p>Isolated child environment (no API keys leaked); all discovered tools go through the Tool Broker</p></div>
        </div>
        <form className="mcp-form" onSubmit={(e) => void addMcp(e)}>
          <input value={mcpName} onChange={(e) => setMcpName(e.currentTarget.value)} placeholder="Server name" aria-label="MCP server name" />
          <input value={mcpCmd} onChange={(e) => setMcpCmd(e.currentTarget.value)} placeholder="Command (e.g. npx)" aria-label="MCP server command" />
          <input value={mcpArgs} onChange={(e) => setMcpArgs(e.currentTarget.value)} placeholder="Args (space separated)" aria-label="MCP server arguments" />
          <select value={mcpRisk} onChange={(e) => setMcpRisk(e.currentTarget.value as RiskLevel)} aria-label="Default MCP risk level">
            <option value="R1">R1</option><option value="R2">R2</option><option value="R3">R3</option>
          </select>
          <button type="submit" disabled={apiState !== 'connected' || !mcpName.trim() || !mcpCmd.trim()}>Add</button>
        </form>
        {mcpServers.map((srv) => (
          <div className="ops-item-row" key={srv.id}>
            <div><strong><Cpu size={13} /> {srv.name}</strong><small>{srv.command} {srv.args.join(' ')} · {srv.status} · {srv.tools_count} tools</small></div>
            <div className="ops-row-btns">
              <button type="button" className="inspect-task-btn" onClick={() => void syncMcp(srv.id)}><Play size={11} /> Sync</button>
              <button type="button" className="archive-project-button" onClick={() => void deleteMcp(srv.id)}>Delete</button>
            </div>
          </div>
        ))}
      </section>
    </div>
  )
}

export type UiTaskStatus = 'Queued' | 'Running' | 'Complete' | 'Cancelled'
export type RiskLevel = 'R0' | 'R1' | 'R2' | 'R3' | 'R4'

export type ApiTask = {
  id: string
  title: string
  detail: string
  status: 'queued' | 'running' | 'complete' | 'cancelled'
  agent: string
  created_at: string
  project_id?: string | null
  plan_status?: 'unplanned' | 'planned'
  risk_level?: RiskLevel | null
  interaction_type?: string | null
}

export type ApiModelProviderStatus = {
  provider: string
  model: string
  role: 'primary' | 'fallback' | 'optional'
  configured: boolean
  enabled: boolean
}

export type ApiModelStatus = {
  provider: string
  model: string
  configured: boolean
  status: string
  max_output_tokens: number
  daily_token_limit: number
  tokens_today: number
  tokens_remaining_today: number
  fallback_enabled: boolean
  providers: ApiModelProviderStatus[]
  requests_today: number
  input_tokens_today: number
  output_tokens_today: number
}

export type ApiModelProbeResponse = {
  ok: boolean
  provider: string
  model: string
  latency_ms: number
  usage: { input_tokens: number; output_tokens: number; total_tokens: number }
  detail: string
}

export type ApiGeneration = {
  request_id: string
  provider: string
  model: string
  text: string
  usage: { input_tokens: number; output_tokens: number; total_tokens: number }
  usage_estimated: boolean
  created_at: string
}

export type ApiRegistryItem = { name: string; status: string; detail: string }
export type ApiRegistry = { state: 'ready' | 'partial' | 'not_connected'; message: string; items: ApiRegistryItem[] }
export type ApiTaskLog = { id: string; title: string; status: string; detail: string; created_at: string }
export type ApiTaskLogStatus = { message: string; items: ApiTaskLog[] }
export type ApiProject = { id: string; name: string; description: string; status: 'active' | 'archived'; created_at: string }
export type ApiProjectFile = { id: string; project_id: string; filename: string; media_type: string; size_bytes: number; sha256: string; created_at: string }
export type ApiProjectMemory = { id: string; project_id: string; text: string; created_at: string; updated_at: string }
export type ApiApprovalRequest = {
  id: string
  title: string
  detail: string
  source: string
  task_id: string | null
  status: 'pending' | 'approved' | 'rejected'
  created_at: string
  updated_at: string
  risk_level?: RiskLevel | null
  action_hash?: string | null
  bound_target?: string | null
  expires_at?: string | null
  consumed_at?: string | null
}
export type ApiMemory = { id: string; text: string; created_at: string; updated_at: string }

export type ApiTaskAttachment = {
  id: string
  task_id: string
  filename: string
  media_type: string
  size_bytes: number
  sha256: string
  created_at: string
}

export type ApiSystemControlState = {
  emergency_stop: boolean
  reason: string
  updated_at: string | null
  active_provider: string
  active_model: string
  model_configured: boolean
  pending_approvals: number
  planned_tasks: number
  queued_tasks: number
}

export type ApiCapabilityCategory = 'system_service' | 'cli_tool' | 'ai_agent' | 'desktop_app' | 'integration'
export type ApiCapabilityStatus = 'available' | 'enabled' | 'installed' | 'disabled' | 'not_configured' | 'not_connected' | 'missing'

export type ApiCapabilityItem = {
  id: string
  name: string
  category: ApiCapabilityCategory
  status: ApiCapabilityStatus
  version: string | null
  risk_level: RiskLevel
  detail: string
  source: 'runtime' | 'host_probe'
  connector_ready: boolean
  install_hint: string | null
  aliases: string[]
}

export type ApiCapabilityCatalog = {
  state: 'ready' | 'partial' | 'not_connected'
  message: string
  host_os: string
  host_arch: string
  scanned_at: string
  summary: Record<string, number>
  items: ApiCapabilityItem[]
}

export type ApiCapabilityGap = {
  requirement: string
  status: 'satisfied' | 'installed_unconnected' | 'disconnected' | 'missing'
  matched_capability_id: string | null
  matched_name: string | null
  version: string | null
  detail: string
  recommendation: string
}

export type ApiCapabilityGapReport = {
  scanned_at: string
  total_required: number
  satisfied_count: number
  installed_unconnected_count: number
  disconnected_count: number
  missing_count: number
  gaps: ApiCapabilityGap[]
}

export type ApiIntentRecord = {
  user_objective: string
  interaction_type: 'conversation' | 'research' | 'action' | 'planning' | 'hybrid'
  summary: string
  entities: string[]
  constraints: string[]
  expected_deliverables: string[]
  missing_information: string[]
  ambiguity_level: 'low' | 'medium' | 'high'
  requires_external_action: boolean
  required_capabilities: string[]
  risk_hint: RiskLevel
}

export type ApiContextManifest = {
  include_personal_preferences: boolean
  include_project_memory: boolean
  include_project_files_metadata: boolean
  project_id: string | null
  project_name: string | null
  items: Array<{ category: string; label: string; count: number }>
}

export type ApiTaskNode = {
  id: string
  plan_id: string
  task_id: string
  step_key: string
  position: number
  title: string
  description: string
  agent_role: string
  required_capability: string | null
  depends_on: string[]
  risk_level: RiskLevel
  policy_decision: 'plan_only' | 'requires_approval' | 'blocked'
  policy_reason: string
  action_target: string
  verification_criteria: string
  capability_status: string
  status: 'planned' | 'awaiting_approval' | 'blocked' | 'approved' | 'rejected' | 'running' | 'completed' | 'failed' | 'cancelled'
  approval_id: string | null
  action_hash: string
  output_text?: string | null
  created_at: string
}

export type ApiToolDefinition = {
  name: string
  connector_id: string
  description: string
  risk_level: RiskLevel
  input_schema: Record<string, unknown>
  source: 'builtin' | 'mcp'
  enabled: boolean
}

export type ApiToolCall = {
  id: string
  tool_name: string
  connector_id: string
  task_id: string | null
  approval_id: string | null
  actor: string
  risk_level: RiskLevel
  status: 'succeeded' | 'failed' | 'blocked' | 'approval_required'
  action_hash: string
  arguments_summary: string
  output_summary: string
  error: string | null
  duration_ms: number
  created_at: string
}

export type ApiExtensionCatalogEntry = {
  id: string
  name: string
  binary: string | null
  official_url: string
  license: string
  cost: string
  disk_estimate_mb: number
  install_command: string
  uninstall_command: string
  security_notes: string
  capabilities_added: string[]
  installed_locally: boolean
}

export type ApiExtensionProposal = {
  id: string
  extension_id: string
  name: string
  official_url: string
  license: string
  cost: string
  disk_estimate_mb: number
  install_command: string
  uninstall_command: string
  security_notes: string
  status: 'proposed' | 'approved' | 'installed_verified' | 'rejected' | 'removed'
  approval_id: string | null
  detected_version: string | null
  created_at: string
  updated_at: string
}

export type ApiConnectorInfo = {
  id: string
  name: string
  category: string
  status: string
  risk_level: RiskLevel
  auth_state: string
  scopes: string[]
  tools: string[]
  health: string
  version: string
  detail: string
}

export type ApiMcpServer = {
  id: string
  name: string
  command: string
  args: string[]
  default_risk_level: RiskLevel
  enabled: boolean
  status: string
  tools_count: number
  last_error: string | null
  last_synced_at: string | null
  created_at: string
}

export type ApiAgentManifest = {
  id: string
  name: string
  version: string
  role: string
  description: string
  accepted_tasks: string[]
  allowed_tools: string[]
  model_profile: 'fast' | 'reasoning' | 'multimodal'
  max_risk_autonomous: RiskLevel
  timeout_seconds: number
  max_iterations: number
  health: 'ready' | 'partial' | 'not_connected'
}

export type ApiCodingAdapter = {
  id: string
  name: string
  binary: string
  installed: boolean
  isolation: string
  methods: string[]
}

export type ApiCodingWorkspace = {
  id: string
  task_id: string | null
  adapter: string
  branch: string
  worktree_path: string
  prompt: string
  status: string
  created_at: string
}

export type ApiAgentRun = {
  id: string
  task_id: string
  node_id: string | null
  agent_id: string
  status: string
  summary: string
  output: string
  verification_passed: boolean
  duration_ms: number
  created_at: string
  finished_at: string | null
}

export type ApiResearchSource = {
  id: string
  finding_id: string
  source_type: string
  title: string
  authors: string
  url: string
  identifier: string
  published: string
  snippet: string
  credibility: string
}

export type ApiResearchFinding = {
  id: string
  project_id: string | null
  query: string
  title: string
  summary_markdown: string
  verified_citations: string[]
  unverified_citations: string[]
  provider: string
  model: string
  sources: ApiResearchSource[]
  created_at: string
}

export type ApiCreativeBrief = {
  id: string
  project_id: string | null
  title: string
  brief: {
    title?: string
    concept_summary?: string
    design_principles?: string[]
    palette?: string[]
    typography?: string
    deliverables?: string[]
    storyboard_steps?: string[]
  }
  asset_id: string | null
  asset_filename: string | null
  provider: string
  model: string
  created_at: string
}

export type ApiGeneratedAsset = {
  id: string
  project_id: string | null
  kind: string
  filename: string
  media_type: string
  size_bytes: number
  description: string
  created_at: string
}

export type ApiVoiceOption = {
  name: string
  locale: string
  is_british: boolean
  is_recommended: boolean
}

export type ApiVoiceCatalog = {
  engine: 'macos_say' | 'browser_only'
  available: boolean
  recommended_voice: string | null
  recommended_locale: string
  default_rate_wpm: number
  default_pitch: number
  persona: 'jarvis' | 'neutral'
  voices: ApiVoiceOption[]
  note: string
}

export type ApiMorningBriefing = {
  generated_at: string
  provider: string
  spoken_text: string
  facts: {
    queued_tasks: number
    planned_tasks: number
    pending_approvals: number
    active_projects: number
  }
}

export type ApiMetrics = {
  generated_at: string
  tasks: { total: number; by_status: Record<string, number>; completion_rate: number }
  nodes: Record<string, number>
  agent_runs: { total: number; succeeded: number; failed: number; avg_duration_ms: number }
  tool_calls: { total: number; succeeded: number; blocked: number; failed: number; success_rate: number; avg_duration_ms: number }
  approvals: Record<string, number>
  knowledge: { research_reports: number; creative_briefs: number; generated_assets: number }
  model_usage_today: Array<{ provider: string; requests: number; total_tokens: number }>
}

export type ApiTaskPlanRecord = {
  id: string
  task_id: string
  intent: ApiIntentRecord
  plan_summary: string
  context_manifest: ApiContextManifest
  capability_gaps: ApiCapabilityGapReport
  policy_summary: string
  provider: string
  model: string
  overall_risk_level: RiskLevel
  created_at: string
}

export type ApiTaskPlanDetail = {
  task: ApiTask
  plan: ApiTaskPlanRecord
  nodes: ApiTaskNode[]
  approvals_created: ApiApprovalRequest[]
}

export type ApiAuditEvent = {
  id: string
  event_type: string
  actor: string
  task_id: string | null
  approval_id: string | null
  risk_level: RiskLevel | null
  decision: string | null
  summary: string
  metadata: Record<string, unknown>
  created_at: string
}

export type PlanContextOptions = {
  project_id?: string | null
  include_personal_preferences?: boolean
  include_project_memory?: boolean
  include_project_files_metadata?: boolean
}

const apiBaseUrl = (import.meta.env?.VITE_MARS_API_BASE_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '')

function websocketUrl() {
  const configured = import.meta.env?.VITE_MARS_WS_URL
  if (configured) return configured
  const url = new URL(apiBaseUrl)
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
  url.pathname = '/ws'
  url.search = ''
  return url.toString()
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(apiBaseUrl + path, {
    ...init,
    cache: 'no-store',
    headers: { 'Content-Type': 'application/json', ...init?.headers },
  })
  if (!response.ok) {
    let detail = 'M.A.R.S API returned ' + response.status
    try {
      const payload = (await response.json()) as { detail?: string }
      if (typeof payload?.detail === 'string' && payload.detail.trim()) {
        detail = payload.detail
      }
    } catch {
      // Preserve status-based fallback when response is not JSON.
    }
    throw new Error(detail)
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export function getMarsHealth() {
  return apiFetch<{ status: string; service: string; version: string }>('/health')
}

export function getMarsSystemStatus() {
  return apiFetch<ApiSystemControlState>('/api/v1/system/status')
}

export function engageMarsEmergencyStop(reason: string) {
  return apiFetch<ApiSystemControlState>('/api/v1/system/emergency-stop', {
    method: 'POST',
    body: JSON.stringify({ reason }),
  })
}

export function resumeMarsSystem() {
  return apiFetch<ApiSystemControlState>('/api/v1/system/resume', { method: 'POST' })
}

export function getMarsTasks() {
  return apiFetch<ApiTask[]>('/api/v1/tasks')
}

export function getMarsModelStatus() {
  return apiFetch<ApiModelStatus>('/api/v1/models')
}

export function probeMarsModelProvider() {
  return apiFetch<ApiModelProbeResponse>('/api/v1/models/probe', { method: 'POST' })
}

export function getMarsCapabilities() {
  return apiFetch<ApiRegistry>('/api/v1/capabilities')
}

export function getMarsCapabilityDiscovery(refresh = false) {
  return apiFetch<ApiCapabilityCatalog>(`/api/v1/capabilities/discovery${refresh ? '?refresh=true' : ''}`)
}

export function checkMarsCapabilityGaps(requirements: string[]) {
  return apiFetch<ApiCapabilityGapReport>('/api/v1/capabilities/gaps', {
    method: 'POST',
    body: JSON.stringify({ requirements }),
  })
}

export function getMarsIntegrations() {
  return apiFetch<ApiRegistry>('/api/v1/integrations')
}

export function getMarsApprovals() {
  return apiFetch<ApiRegistry>('/api/v1/approvals')
}

export function getMarsApprovalRequests() {
  return apiFetch<ApiApprovalRequest[]>('/api/v1/approval-requests?limit=100')
}

export function respondToMarsApproval(approvalId: string, decision: 'approve' | 'reject') {
  return apiFetch<ApiApprovalRequest>(`/api/v1/approval-requests/${encodeURIComponent(approvalId)}/${decision}`, { method: 'POST' })
}

export function getMarsLogs(limit = 50) {
  return apiFetch<ApiTaskLogStatus>(`/api/v1/logs?limit=${limit}`)
}

export function getMarsAuditEvents(limit = 50) {
  return apiFetch<ApiAuditEvent[]>(`/api/v1/audit-events?limit=${limit}`)
}

export function getMarsProjects() {
  return apiFetch<ApiProject[]>('/api/v1/projects')
}

export function createMarsProject(name: string, description: string) {
  return apiFetch<ApiProject>('/api/v1/projects', {
    method: 'POST',
    body: JSON.stringify({ name, description }),
  })
}

export function archiveMarsProject(projectId: string) {
  return apiFetch<ApiProject>(`/api/v1/projects/${encodeURIComponent(projectId)}/archive`, { method: 'POST' })
}

export function getMarsProjectFiles(projectId: string) {
  return apiFetch<ApiProjectFile[]>(`/api/v1/projects/${encodeURIComponent(projectId)}/files?limit=50`)
}

export function getMarsProjectMemories(projectId: string) {
  return apiFetch<ApiProjectMemory[]>(`/api/v1/projects/${encodeURIComponent(projectId)}/memories?limit=200`)
}

export function createMarsProjectMemory(projectId: string, text: string) {
  return apiFetch<ApiProjectMemory>(`/api/v1/projects/${encodeURIComponent(projectId)}/memories`, {
    method: 'POST',
    body: JSON.stringify({ text }),
  })
}

export function updateMarsProjectMemory(projectId: string, memoryId: string, text: string) {
  return apiFetch<ApiProjectMemory>(`/api/v1/projects/${encodeURIComponent(projectId)}/memories/${encodeURIComponent(memoryId)}`, {
    method: 'PATCH',
    body: JSON.stringify({ text }),
  })
}

export function deleteMarsProjectMemory(projectId: string, memoryId: string) {
  return apiFetch<void>(`/api/v1/projects/${encodeURIComponent(projectId)}/memories/${encodeURIComponent(memoryId)}`, {
    method: 'DELETE',
  })
}

export async function uploadMarsProjectFile(projectId: string, file: File) {
  const form = new FormData()
  form.append('file', file)
  const response = await fetch(`${apiBaseUrl}/api/v1/projects/${encodeURIComponent(projectId)}/files`, {
    method: 'POST',
    headers: { Accept: 'application/json' },
    body: form,
  })
  if (!response.ok) {
    let detail = 'M.A.R.S API returned ' + response.status
    try {
      const payload = (await response.json()) as { detail?: string }
      if (payload.detail) detail = payload.detail
    } catch {
      // Keep the status-based message when the host returned a non-JSON error.
    }
    throw new Error(detail)
  }
  return response.json() as Promise<ApiProjectFile>
}

export function downloadMarsProjectFile(projectId: string, fileId: string) {
  const path = `/api/v1/projects/${encodeURIComponent(projectId)}/files/${encodeURIComponent(fileId)}/download`
  window.open(apiBaseUrl + path, '_blank', 'noopener,noreferrer')
}

export function deleteMarsProjectFile(projectId: string, fileId: string) {
  return apiFetch<void>(`/api/v1/projects/${encodeURIComponent(projectId)}/files/${encodeURIComponent(fileId)}`, { method: 'DELETE' })
}

export function getMarsTaskAttachments(taskId: string) {
  return apiFetch<ApiTaskAttachment[]>(`/api/v1/tasks/${encodeURIComponent(taskId)}/attachments`)
}

export async function uploadMarsTaskAttachment(taskId: string, file: File) {
  const form = new FormData()
  form.append('file', file)
  const response = await fetch(`${apiBaseUrl}/api/v1/tasks/${encodeURIComponent(taskId)}/attachments`, {
    method: 'POST',
    headers: { Accept: 'application/json' },
    body: form,
  })
  if (!response.ok) {
    let detail = 'M.A.R.S API returned ' + response.status
    try {
      const payload = (await response.json()) as { detail?: string }
      if (payload.detail) detail = payload.detail
    } catch {
      // Keep status-based fallback.
    }
    throw new Error(detail)
  }
  return response.json() as Promise<ApiTaskAttachment>
}

export function downloadMarsTaskAttachment(taskId: string, attachmentId: string) {
  const path = `/api/v1/tasks/${encodeURIComponent(taskId)}/attachments/${encodeURIComponent(attachmentId)}/download`
  window.open(apiBaseUrl + path, '_blank', 'noopener,noreferrer')
}

export function deleteMarsTaskAttachment(taskId: string, attachmentId: string) {
  return apiFetch<void>(`/api/v1/tasks/${encodeURIComponent(taskId)}/attachments/${encodeURIComponent(attachmentId)}`, { method: 'DELETE' })
}

export function getMarsMemories() {
  return apiFetch<ApiMemory[]>('/api/v1/memories?limit=500')
}

export function createMarsMemory(text: string, id?: string) {
  return apiFetch<ApiMemory>('/api/v1/memories', {
    method: 'POST',
    body: JSON.stringify({ id, text }),
  })
}

export function updateMarsMemory(memoryId: string, text: string) {
  return apiFetch<ApiMemory>(`/api/v1/memories/${encodeURIComponent(memoryId)}`, {
    method: 'PATCH',
    body: JSON.stringify({ text }),
  })
}

export async function deleteMarsMemory(memoryId: string) {
  const response = await fetch(`${apiBaseUrl}/api/v1/memories/${encodeURIComponent(memoryId)}`, {
    method: 'DELETE',
    cache: 'no-store',
  })
  if (!response.ok) throw new Error('M.A.R.S API returned ' + response.status)
}

export function generateMarsResponse(
  message: string,
  history: Array<{ role: 'user' | 'assistant'; text: string }>,
  persona: 'jarvis' | 'neutral' = 'jarvis',
) {
  const recentTurns = history.slice(-8).map((turn) => {
    const label = turn.role === 'assistant' ? 'M.A.R.S' : 'User'
    return `${label}: ${turn.text.slice(0, 1000)}`
  })
  const systemPrompt = persona === 'jarvis'
    ? 'You are M.A.R.S, a calm, composed, articulate personal AI assistant inspired by a classic British engineering butler. Speak clearly, politely, and concisely—dry understated competence, never theatrical slang, never overly wordy. You have no execution tools in this conversation unless explicitly invoked via the Tool Broker. Never claim that you performed an external action, changed a file, or executed a task. State limitations plainly when a capability is disconnected.'
    : 'You are M.A.R.S, a helpful personal AI assistant. Reply naturally and concisely. You have no tools in this conversation. Never claim that you performed an external action, changed a file, or executed a task. Explain when a request needs a capability that is not connected.'
  const prompt = [
    systemPrompt,
    recentTurns.length ? `Recent conversation:\n${recentTurns.join('\n')}` : '',
    `Current user message:\n${message.slice(0, 3000)}`,
  ].filter(Boolean).join('\n\n')
  return apiFetch<ApiGeneration>('/api/v1/models/generate', {
    method: 'POST',
    body: JSON.stringify({ prompt, max_output_tokens: 512, purpose: 'voice' }),
  })
}

export function executeMarsTask(taskId: string) {
  return apiFetch<{ task_id: string; status: string; detail: string; executed_steps: number; paused: boolean; has_blocked: boolean; failed: boolean }>(
    `/api/v1/tasks/${encodeURIComponent(taskId)}/execute`,
    { method: 'POST' },
  )
}

export function getMarsAgentRuns(taskId?: string) {
  const qs = taskId ? `?task_id=${encodeURIComponent(taskId)}` : ''
  return apiFetch<ApiAgentRun[]>(`/api/v1/agent-runs${qs}`)
}

export function getMarsAgentManifests() {
  return apiFetch<ApiAgentManifest[]>('/api/v1/agents/manifests')
}

export function getMarsCodingAdapters() {
  return apiFetch<ApiCodingAdapter[]>('/api/v1/agents/coding-adapters')
}

export function getMarsCodingWorkspaces() {
  return apiFetch<ApiCodingWorkspace[]>('/api/v1/coding-workspaces')
}

export function createMarsCodingWorkspace(prompt: string, adapter = 'development_agent') {
  return apiFetch<ApiCodingWorkspace>('/api/v1/coding-workspaces', {
    method: 'POST',
    body: JSON.stringify({ prompt, adapter }),
  })
}

export function deleteMarsCodingWorkspace(workspaceId: string) {
  return apiFetch<void>(`/api/v1/coding-workspaces/${encodeURIComponent(workspaceId)}`, { method: 'DELETE' })
}

export function getMarsTools() {
  return apiFetch<ApiToolDefinition[]>('/api/v1/tools')
}

export function getMarsToolCalls(limit = 30) {
  return apiFetch<ApiToolCall[]>(`/api/v1/tool-calls?limit=${limit}`)
}

export function getMarsExtensionCatalog() {
  return apiFetch<ApiExtensionCatalogEntry[]>('/api/v1/extensions/catalog')
}

export function getMarsExtensionProposals() {
  return apiFetch<ApiExtensionProposal[]>('/api/v1/extensions/proposals')
}

export function proposeMarsExtension(extensionId: string) {
  return apiFetch<ApiExtensionProposal>('/api/v1/extensions/propose', {
    method: 'POST',
    body: JSON.stringify({ extension_id: extensionId }),
  })
}

export function verifyMarsExtensionProposal(proposalId: string) {
  return apiFetch<ApiExtensionProposal>(`/api/v1/extensions/proposals/${encodeURIComponent(proposalId)}/verify`, { method: 'POST' })
}

export function removeMarsExtensionProposal(proposalId: string) {
  return apiFetch<ApiExtensionProposal>(`/api/v1/extensions/proposals/${encodeURIComponent(proposalId)}/remove`, { method: 'POST' })
}

export function getMarsIntegrationRegistry() {
  return apiFetch<ApiConnectorInfo[]>('/api/v1/integrations/registry')
}

export function getMarsMcpServers() {
  return apiFetch<ApiMcpServer[]>('/api/v1/mcp/servers')
}

export function registerMarsMcpServer(payload: { name: string; command: string; args: string[]; default_risk_level: RiskLevel }) {
  return apiFetch<ApiMcpServer>('/api/v1/mcp/servers', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function syncMarsMcpServer(serverId: string) {
  return apiFetch<ApiMcpServer>(`/api/v1/mcp/servers/${encodeURIComponent(serverId)}/sync`, { method: 'POST' })
}

export function deleteMarsMcpServer(serverId: string) {
  return apiFetch<void>(`/api/v1/mcp/servers/${encodeURIComponent(serverId)}`, { method: 'DELETE' })
}

export function getMarsResearchReports() {
  return apiFetch<ApiResearchFinding[]>('/api/v1/research')
}

export function createMarsResearchReport(query: string, projectId?: string | null) {
  return apiFetch<ApiResearchFinding>('/api/v1/research', {
    method: 'POST',
    body: JSON.stringify({ query, project_id: projectId || null }),
  })
}

export function getMarsCreativeBriefs() {
  return apiFetch<ApiCreativeBrief[]>('/api/v1/creative/briefs')
}

export function createMarsCreativeBrief(prompt: string, projectId?: string | null, includePrefs = false) {
  return apiFetch<ApiCreativeBrief>('/api/v1/creative/briefs', {
    method: 'POST',
    body: JSON.stringify({ prompt, project_id: projectId || null, include_personal_preferences: includePrefs, generate_svg_concept: true }),
  })
}

export function getMarsAssets() {
  return apiFetch<ApiGeneratedAsset[]>('/api/v1/assets')
}

export function getMarsAssetUrl(assetId: string) {
  return `${apiBaseUrl}/api/v1/assets/${encodeURIComponent(assetId)}/download`
}

export function searchMarsKnowledge(query: string) {
  return apiFetch<{ query: string; results: Array<{ doc_id: string; kind: string; project_id: string; title: string; snippet: string }> }>(
    `/api/v1/search?q=${encodeURIComponent(query)}`,
  )
}

export function getMarsVoiceCatalog() {
  return apiFetch<ApiVoiceCatalog>('/api/v1/voice/voices')
}

export async function synthesizeMarsJarvisAudio(text: string, voice?: string | null, rateWpm = 178): Promise<Blob> {
  const response = await fetch(`${apiBaseUrl}/api/v1/voice/speak`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text, voice: voice || null, rate_wpm: rateWpm }),
  })
  if (!response.ok) {
    throw new Error('Speech synthesis failed (' + response.status + ')')
  }
  return response.blob()
}

export function getMarsMorningBriefing() {
  return apiFetch<ApiMorningBriefing>('/api/v1/briefing', { method: 'POST' })
}

export function getMarsMetrics() {
  return apiFetch<ApiMetrics>('/api/v1/metrics')
}

export type ApiSkydiveStatus = {
  available: boolean
  platform: string
  helper_path: string | null
  screen_recording: boolean
  accessibility: boolean
  frontmost_app: string
  screen_width: number
  screen_height: number
  note: string
}

export type ApiSkydiveAnnotation = {
  label: string
  explanation: string
  kind: 'ring' | 'box' | 'arrow' | 'label'
  x_pct: number
  y_pct: number
  w_pct: number
  h_pct: number
}

export type ApiSkydiveGuideResponse = {
  capture_id: string
  image_filename: string
  image_url: string
  frontmost_app: string
  summary: string
  spoken_reply: string
  annotations: ApiSkydiveAnnotation[]
  provider: string
  model: string
  created_at: string
}

export type ApiSkydiveActionProposal = {
  id: string
  capture_id: string
  image_url: string
  action: 'click' | 'double_click' | 'type_text' | 'hotkey' | 'scroll' | 'open_app' | 'done' | 'ask_user'
  label: string
  reason: string
  spoken_reply: string
  x_pct: number
  y_pct: number
  text: string
  key: string
  modifiers: string
  scroll_dx: number
  scroll_dy: number
  app_name: string
  risk_level: RiskLevel
  auto_executable: boolean
  screen_width: number
  screen_height: number
  provider: string
  model: string
  created_at: string
}

export type ApiSmartCommandResponse = {
  mode: 'conversation' | 'tool_action' | 'skydive_guide' | 'briefing' | 'research' | 'creative' | 'plan_and_run' | 'approval_needed' | 'blocked'
  objective: string
  spoken_reply: string
  detail: string
  task_id: string | null
  risk_level: RiskLevel
  payload: Record<string, unknown>
}

export function getMarsSkydiveStatus() {
  return apiFetch<ApiSkydiveStatus>('/api/v1/skydive/status')
}

export function requestMarsSkydivePermissions() {
  return apiFetch<ApiSkydiveStatus>('/api/v1/skydive/request-permissions', { method: 'POST' })
}

export function getMarsSkydiveCaptureUrl(captureId: string) {
  return `${apiBaseUrl}/api/v1/skydive/captures/${encodeURIComponent(captureId)}`
}

export function runMarsSkydiveGuide(question: string) {
  return apiFetch<ApiSkydiveGuideResponse>('/api/v1/skydive/guide', {
    method: 'POST',
    body: JSON.stringify({ question }),
  })
}

export function proposeMarsSkydiveAction(question: string) {
  return apiFetch<ApiSkydiveActionProposal>('/api/v1/skydive/propose-action', {
    method: 'POST',
    body: JSON.stringify({ question }),
  })
}

export function executeMarsSkydiveAction(payload: {
  action: 'click' | 'double_click' | 'type_text' | 'hotkey' | 'scroll' | 'open_app'
  proposal_id?: string | null
  x_pct: number
  y_pct: number
  text?: string
  key?: string
  modifiers?: string
  scroll_dx?: number
  scroll_dy?: number
  app_name?: string
  label?: string
  risk_level?: RiskLevel
  confirmed: boolean
}) {
  return apiFetch<{ ok: boolean; action: string; x: number; y: number; risk_level: RiskLevel }>('/api/v1/skydive/execute-action', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function sendMarsSmartCommand(
  transcript: string,
  source: 'wake_voice' | 'voice' | 'text' | 'hotkey' = 'wake_voice',
  persona: 'jarvis' | 'neutral' = 'jarvis',
) {
  return apiFetch<ApiSmartCommandResponse>('/api/v1/smart-command', {
    method: 'POST',
    body: JSON.stringify({ transcript, source, persona }),
  })
}

export type ApiFreeResource = {
  id: string
  name: string
  category: 'ai_models' | 'coding_agents' | 'video_audio' | 'design_web' | 'research_data' | 'automation_knowledge'
  cost: string
  official_url: string
  what_it_unlocks: string
  integration_method: string
  installed_or_connected: boolean
  detected_note: string
  setup_steps: string
  privacy_note: string
}

export type ApiExternalTool = {
  id: string
  name: string
  category: string
  available: boolean
  running_now: boolean
  running_pids: number[]
  mode: 'cli_headless' | 'app_handoff' | 'url_handoff'
  binary_or_app: string | null
  official_url: string | null
  capabilities: string[]
  how_mars_communicates: string
  risk_level: RiskLevel
}

export type ApiExternalToolSession = {
  id: string
  tool_id: string
  mode: 'cli_headless' | 'app_handoff' | 'url_handoff'
  prompt: string
  cwd: string | null
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'awaiting_user' | 'cancelled'
  pid: number | null
  stdout_tail: string
  stderr_tail: string
  exit_code: number | null
  clipboard_copied: boolean
  summary: string
  created_at: string
  updated_at: string
  finished_at: string | null
}

export type ApiResolveStatus = {
  installed: boolean
  version: string | null
  running: boolean
  fusionscript_present: boolean
  external_scripting_available: boolean
  lut_count: number
  sample_film_luts: string[]
  workflow_note: string
}

export type ApiCinematicEditResult = {
  id: string
  title: string
  mp4_asset_id: string
  mp4_filename: string
  fcpxml_asset_id: string | null
  fcpxml_filename: string | null
  edl_asset_id: string | null
  edl_filename: string | null
  srt_asset_id: string | null
  duration_seconds: number
  grade_applied: string
  lut_used: string | null
  aspect_ratio: string
  clip_count: number
  resolve_opened: boolean
  resolve_script_note: string
}

export type ApiReferenceMedia = {
  id: string
  filename: string
  kind: 'video' | 'image' | 'audio' | 'document'
  media_type: string
  size_bytes: number
  duration_seconds: number | null
  width: number | null
  height: number | null
  storage_key: string
  created_at: string
}

export type ApiReferenceAnalyzeResponse = {
  summary: string
  visual_observations: string[]
  pacing_and_style: string
  delivered_output: string
  provider: string
  model: string
  frames_inspected: number
  rendered_edit: ApiCinematicEditResult | null
}

export function getMarsFreeResources() {
  return apiFetch<ApiFreeResource[]>('/api/v1/resources/free')
}

export function getMarsExternalTools() {
  return apiFetch<ApiExternalTool[]>('/api/v1/external-tools')
}

export function getMarsExternalToolSessions(limit = 30) {
  return apiFetch<ApiExternalToolSession[]>(`/api/v1/external-tools/sessions?limit=${limit}`)
}

export function dispatchMarsExternalTool(payload: {
  tool_id: string
  prompt: string
  cwd?: string | null
  timeout_seconds?: number
  target_url?: string | null
  open_app?: boolean
}) {
  return apiFetch<ApiExternalToolSession>('/api/v1/external-tools/dispatch', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function cancelMarsExternalToolSession(sessionId: string) {
  return apiFetch<ApiExternalToolSession>(`/api/v1/external-tools/sessions/${encodeURIComponent(sessionId)}/cancel`, {
    method: 'POST',
  })
}

export function completeMarsExternalToolSession(sessionId: string, note: string) {
  return apiFetch<ApiExternalToolSession>(`/api/v1/external-tools/sessions/${encodeURIComponent(sessionId)}/complete`, {
    method: 'POST',
    body: JSON.stringify({ note }),
  })
}

export function getMarsResolveStatus() {
  return apiFetch<ApiResolveStatus>('/api/v1/studio/resolve-status')
}

export function openMarsResolve() {
  return apiFetch<{ ok: boolean; status: ApiResolveStatus }>('/api/v1/studio/open-resolve', { method: 'POST' })
}

export function renderMarsCinematicEdit(payload: {
  title: string
  clips: Array<{
    source_path: string
    start_seconds?: number
    duration_seconds?: number
    speed?: number
    ken_burns?: 'zoom_in' | 'zoom_out' | 'pan_right' | 'static'
    label?: string
  }>
  grade: 'teal_orange' | 'warm_film' | 'noir' | 'moody_cold' | 'vibrant_commercial' | 'clean_natural'
  use_resolve_lut?: boolean
  transition: 'fade' | 'fadeblack' | 'wipeleft' | 'smoothleft' | 'circleopen' | 'cut'
  transition_duration?: number
  aspect_ratio: '16:9' | '2.39:1' | '9:16' | '1:1'
  fps?: number
  film_grain?: boolean
  vignette?: boolean
  audio_path?: string | null
  export_resolve_timeline?: boolean
  auto_captions?: boolean
  open_in_resolve?: boolean
}) {
  return apiFetch<ApiCinematicEditResult>('/api/v1/studio/cinematic-edit', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function getMarsReferences() {
  return apiFetch<ApiReferenceMedia[]>('/api/v1/references')
}

export async function uploadMarsReference(file: File): Promise<ApiReferenceMedia> {
  const form = new FormData()
  form.append('file', file)
  const response = await fetch(`${apiBaseUrl}/api/v1/references/upload`, {
    method: 'POST',
    body: form,
  })
  if (!response.ok) {
    const detail = await response.text().catch(() => 'Upload failed.')
    throw new Error(detail)
  }
  return response.json() as Promise<ApiReferenceMedia>
}

export function deleteMarsReference(refId: string) {
  return apiFetch<void>(`/api/v1/references/${encodeURIComponent(refId)}`, { method: 'DELETE' })
}

export function analyzeMarsReferences(payload: {
  reference_ids: string[]
  instruction: string
  mode: 'analyze' | 'match_video_edit' | 'creative_direction' | 'task_plan'
  transcribe_audio?: boolean
  frames_per_video?: number
  render_title?: string
  open_in_resolve?: boolean
}) {
  return apiFetch<ApiReferenceAnalyzeResponse>('/api/v1/references/analyze-and-deliver', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export type ApiReflectionRecord = {
  id: string
  task_id: string | null
  trigger: string
  performance_score: number
  summary: string
  shortcomings: string[]
  provider: string
  model: string
  created_at: string
}

export type ApiImprovementProposal = {
  id: string
  reflection_id: string
  kind: 'extension' | 'mcp_server' | 'custom_agent' | 'ollama_model' | 'api_config' | 'lesson'
  title: string
  shortcoming: string
  rationale: string
  risk_level: RiskLevel
  action_key: string
  action_payload: Record<string, unknown>
  status: 'pending_approval' | 'approved_applied' | 'needs_manual_action' | 'rejected' | 'failed'
  approval_id: string | null
  result_note: string
  created_at: string
  resolved_at: string | null
}

export type ApiReflectionLesson = {
  id: string
  category: string
  lesson: string
  source_reflection_id: string | null
  enabled: boolean
  created_at: string
}

export type ApiCustomAgent = {
  id: string
  name: string
  role: string
  description: string
  accepted_tasks: string[]
  allowed_tools: string[]
  model_profile: 'fast' | 'reasoning' | 'multimodal'
  max_risk_autonomous: 'R0' | 'R1'
  enabled: boolean
  created_at: string
}

export type ApiEvolutionStatus = {
  latest_score: number | null
  pending_proposals: number
  active_lessons_count: number
  custom_agents_count: number
  reflections: ApiReflectionRecord[]
  proposals: ApiImprovementProposal[]
  lessons: ApiReflectionLesson[]
  custom_agents: ApiCustomAgent[]
}

export function getMarsEvolutionStatus() {
  return apiFetch<ApiEvolutionStatus>('/api/v1/reflections/status')
}

export function runMarsSelfReflection(payload: { task_id?: string | null; use_model?: boolean } = {}) {
  return apiFetch<{ reflection: ApiReflectionRecord; proposals_created: ApiImprovementProposal[] }>('/api/v1/reflections/run', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function approveAndApplyMarsProposal(proposalId: string) {
  return apiFetch<ApiImprovementProposal>(`/api/v1/reflections/proposals/${encodeURIComponent(proposalId)}/approve-and-apply`, {
    method: 'POST',
  })
}

export function rejectMarsProposal(proposalId: string) {
  return apiFetch<ApiImprovementProposal>(`/api/v1/reflections/proposals/${encodeURIComponent(proposalId)}/reject`, {
    method: 'POST',
  })
}

export function deleteMarsLesson(lessonId: string) {
  return apiFetch<void>(`/api/v1/reflections/lessons/${encodeURIComponent(lessonId)}`, { method: 'DELETE' })
}

export function deleteMarsCustomAgent(agentId: string) {
  return apiFetch<void>(`/api/v1/reflections/custom-agents/${encodeURIComponent(agentId)}`, { method: 'DELETE' })
}

export function createMarsTask(objective: string, projectId?: string | null) {
  return apiFetch<ApiTask>('/api/v1/tasks', {
    method: 'POST',
    body: JSON.stringify({ objective, project_id: projectId || null }),
  })
}

export function planMarsTask(objective: string, options: PlanContextOptions = {}) {
  return apiFetch<ApiTaskPlanDetail>('/api/v1/tasks/plan', {
    method: 'POST',
    body: JSON.stringify({
      objective,
      project_id: options.project_id || null,
      include_personal_preferences: Boolean(options.include_personal_preferences),
      include_project_memory: Boolean(options.include_project_memory),
      include_project_files_metadata: Boolean(options.include_project_files_metadata),
    }),
  })
}

export function planExistingMarsTask(taskId: string, options: PlanContextOptions = {}) {
  return apiFetch<ApiTaskPlanDetail>(`/api/v1/tasks/${encodeURIComponent(taskId)}/plan`, {
    method: 'POST',
    body: JSON.stringify({
      project_id: options.project_id || null,
      include_personal_preferences: Boolean(options.include_personal_preferences),
      include_project_memory: Boolean(options.include_project_memory),
      include_project_files_metadata: Boolean(options.include_project_files_metadata),
    }),
  })
}

export function getMarsTaskPlan(taskId: string) {
  return apiFetch<ApiTaskPlanDetail>(`/api/v1/tasks/${encodeURIComponent(taskId)}/plan`)
}

export function cancelMarsTask(taskId: string) {
  return apiFetch<ApiTask>(`/api/v1/tasks/${encodeURIComponent(taskId)}/cancel`, { method: 'POST' })
}

export type UiTask = Omit<ApiTask, 'status'> & { status: UiTaskStatus; time: string }

export function toUiTask(task: ApiTask): UiTask {
  const createdAt = new Date(task.created_at)
  const secondsAgo = Math.max(0, Math.floor((Date.now() - createdAt.getTime()) / 1000))
  const time = secondsAgo < 60
    ? 'Just now'
    : secondsAgo < 3600
      ? Math.floor(secondsAgo / 60) + ' min ago'
      : createdAt.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })
  const status: UiTaskStatus = task.status === 'complete'
    ? 'Complete'
    : task.status === 'running'
      ? 'Running'
      : task.status === 'cancelled'
        ? 'Cancelled'
        : 'Queued'
  return { ...task, status, time }
}

export type MarsEventSubscription = { close: () => void }

export function subscribeToMarsEvents(
  onTaskEvent: () => void,
  onProjectMemoryEvent?: () => void,
  onApprovalEvent?: () => void,
  onSystemEvent?: () => void,
): MarsEventSubscription {
  let closed = false
  let socket: WebSocket | null = null
  let reconnectTimer: number | null = null
  let attempts = 0

  const connect = () => {
    if (closed) return
    try {
      socket = new WebSocket(websocketUrl())
      socket.addEventListener('open', () => {
        attempts = 0
      })
      socket.addEventListener('message', (event) => {
        try {
          const payload = JSON.parse(String(event.data)) as { type?: string }
          if (payload.type?.startsWith('task.') || payload.type?.startsWith('memory.') || payload.type?.startsWith('project.files.')) {
            onTaskEvent()
          }
          if (payload.type?.startsWith('project.memory.')) onProjectMemoryEvent?.()
          if (payload.type?.startsWith('approval.')) onApprovalEvent?.()
          if (payload.type?.startsWith('system.')) onSystemEvent?.()
        } catch {
          // Ignore malformed events; state refreshes from the API.
        }
      })
      socket.addEventListener('close', () => {
        if (closed) return
        attempts += 1
        const delay = Math.min(30_000, 1500 * Math.pow(1.6, Math.min(attempts, 6)))
        reconnectTimer = window.setTimeout(connect, delay)
      })
      socket.addEventListener('error', () => {
        socket?.close()
      })
    } catch {
      // Ignore WebSocket setup errors; periodic polling still keeps UI fresh.
    }
  }

  connect()
  return {
    close: () => {
      closed = true
      if (reconnectTimer !== null) window.clearTimeout(reconnectTimer)
      socket?.close()
    },
  }
}

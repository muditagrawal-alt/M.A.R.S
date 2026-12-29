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
  status: 'planned' | 'awaiting_approval' | 'blocked' | 'approved' | 'rejected' | 'cancelled'
  approval_id: string | null
  action_hash: string
  created_at: string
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
) {
  const recentTurns = history.slice(-8).map((turn) => {
    const label = turn.role === 'assistant' ? 'M.A.R.S' : 'User'
    return `${label}: ${turn.text.slice(0, 1000)}`
  })
  const prompt = [
    'You are M.A.R.S, a helpful personal AI assistant. Reply naturally and concisely. You have no tools in this conversation. Never claim that you performed an external action, changed a file, or executed a task. Explain when a request needs a capability that is not connected.',
    recentTurns.length ? `Recent conversation:\n${recentTurns.join('\n')}` : '',
    `Current user message:\n${message.slice(0, 3000)}`,
  ].filter(Boolean).join('\n\n')
  return apiFetch<ApiGeneration>('/api/v1/models/generate', {
    method: 'POST',
    body: JSON.stringify({ prompt, max_output_tokens: 512, purpose: 'voice' }),
  })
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

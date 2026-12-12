export type UiTaskStatus = 'Queued' | 'Running' | 'Complete' | 'Cancelled'

export type ApiTask = {
  id: string
  title: string
  detail: string
  status: 'queued' | 'running' | 'complete' | 'cancelled'
  agent: string
  created_at: string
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
export type ApiApprovalRequest = { id: string; title: string; detail: string; source: string; task_id: string | null; status: 'pending' | 'approved' | 'rejected'; created_at: string; updated_at: string }
export type ApiMemory = { id: string; text: string; created_at: string; updated_at: string }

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
  if (!response.ok) throw new Error('M.A.R.S API returned ' + response.status)
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export function getMarsHealth() {
  return apiFetch<{ status: string; service: string; version: string }>('/health')
}

export function getMarsTasks() {
  return apiFetch<ApiTask[]>('/api/v1/tasks')
}

export function getMarsModelStatus() {
  return apiFetch<ApiModelStatus>('/api/v1/models')
}

export function getMarsCapabilities() {
  return apiFetch<ApiRegistry>('/api/v1/capabilities')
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
      const payload = await response.json() as { detail?: string }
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

export function createMarsTask(objective: string) {
  return apiFetch<ApiTask>('/api/v1/tasks', {
    method: 'POST',
    body: JSON.stringify({ objective }),
  })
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

export function subscribeToMarsEvents(onTaskEvent: () => void, onProjectMemoryEvent?: () => void, onApprovalEvent?: () => void) {
  try {
    const socket = new WebSocket(websocketUrl())
    socket.addEventListener('message', (event) => {
      try {
        const payload = JSON.parse(String(event.data)) as { type?: string }
        if (payload.type?.startsWith('task.')) onTaskEvent()
        if (payload.type?.startsWith('project.memory.')) onProjectMemoryEvent?.()
        if (payload.type?.startsWith('approval.')) onApprovalEvent?.()
      } catch {
        // Ignore malformed events; task data is reloaded from the API.
      }
    })
    return socket
  } catch {
    return null
  }
}

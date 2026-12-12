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
  role: 'primary' | 'fallback'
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

const apiBaseUrl = (import.meta.env.VITE_MARS_API_BASE_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '')

function websocketUrl() {
  const configured = import.meta.env.VITE_MARS_WS_URL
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

export function subscribeToMarsEvents(onTaskEvent: () => void) {
  try {
    const socket = new WebSocket(websocketUrl())
    socket.addEventListener('message', (event) => {
      try {
        const payload = JSON.parse(String(event.data)) as { type?: string }
        if (payload.type?.startsWith('task.')) onTaskEvent()
      } catch {
        // Ignore malformed events; task data is reloaded from the API.
      }
    })
    return socket
  } catch {
    return null
  }
}

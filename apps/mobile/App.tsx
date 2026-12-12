import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import {
  Alert,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
  type ScrollViewInstance,
} from 'react-native'
import Constants from 'expo-constants'
import { StatusBar } from 'expo-status-bar'
import * as Notifications from 'expo-notifications'
import * as FileSystem from 'expo-file-system/legacy'
import * as Sharing from 'expo-sharing'
import * as SecureStore from 'expo-secure-store'
import * as DocumentPicker from 'expo-document-picker'
import * as ImagePicker from 'expo-image-picker'
import * as Speech from 'expo-speech'
import { ExpoSpeechRecognitionModule, useSpeechRecognitionEvent } from 'expo-speech-recognition'

Notifications.setNotificationHandler({
  handleNotification: async () => ({
    shouldPlaySound: true,
    shouldSetBadge: false,
    shouldShowBanner: true,
    shouldShowList: true,
  }),
})

type Task = {
  id: string
  title: string
  detail: string
  status: 'queued' | 'running' | 'complete' | 'cancelled'
  agent: string
  created_at: string
}

type Memory = { id: string; text: string; created_at: string; updated_at: string }
type Project = { id: string; name: string; description: string; status: 'active' | 'archived'; created_at: string }
type ProjectMemory = { id: string; project_id: string; text: string; created_at: string; updated_at: string }
type ProjectFile = { id: string; project_id: string; filename: string; media_type: string; size_bytes: number; sha256: string; created_at: string }
type ApprovalRequest = { id: string; title: string; detail: string; source: string; task_id: string | null; status: 'pending' | 'approved' | 'rejected'; created_at: string; updated_at: string }
type VoiceMessage = { id: string; role: 'user' | 'assistant'; text: string; provider?: string; model?: string }
type VoiceLocale = 'en-IN' | 'hi-IN' | 'en-US'
type VoiceGeneration = { provider: string; model: string; text: string; created_at: string }
type PendingAttachment = { uri: string; name: string; mimeType: string; size?: number }
type SavedAttachment = { id: string; task_id: string; filename: string; media_type: string; size_bytes: number; sha256: string; created_at: string }

const MAX_ATTACHMENT_BYTES = 15 * 1024 * 1024
const MAX_PROJECT_FILE_BYTES = 15 * 1024 * 1024
const MAX_ATTACHMENTS = 5
const ACCEPTED_EXTENSIONS = new Set(['.csv', '.docx', '.heic', '.heif', '.jpeg', '.jpg', '.json', '.md', '.pdf', '.png', '.txt', '.webp'])
const DOCUMENT_TYPES = [
  'application/pdf',
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  'text/plain',
  'text/markdown',
  'text/csv',
  'application/json',
]

const URL_KEY = 'mars.remote.api-url'
const TOKEN_KEY = 'mars.remote.api-token'
const LOCAL_APPROVAL_ALERTS_KEY = 'mars.local-approval-alerts'
const REMOTE_APPROVAL_PUSH_TOKEN_KEY = 'mars.remote-approval-push-token'
const EAS_PROJECT_ID = Constants.easConfig?.projectId ?? Constants.expoConfig?.extra?.eas?.projectId ?? null
function isTailscaleIpv4(host: string) {
  const octets = host.split('.').map(Number)
  return octets.length === 4
    && octets.every((octet) => Number.isInteger(octet) && octet >= 0 && octet <= 255)
    && octets[0] === 100
    && octets[1] >= 64
    && octets[1] <= 127
}

function isTailscaleMagicDnsHost(host: string) {
  return host.endsWith('.ts.net') && host.split('.').every((label) => /^[a-z0-9-]+$/.test(label))
}

function validateApiUrl(value: string) {
  let parsed: URL
  try {
    parsed = new URL(value.trim())
  } catch {
    throw new Error('Enter a valid API URL.')
  }
  if (!['http:', 'https:'].includes(parsed.protocol) || parsed.username || parsed.password || parsed.search || parsed.hash) {
    throw new Error('Use an HTTP or HTTPS base URL without credentials, query, or fragment.')
  }
  if (parsed.pathname !== '/' && parsed.pathname !== '') throw new Error('Enter the host URL only, without a path.')

  const host = parsed.hostname.toLowerCase()
  const isLoopback = ['localhost', '127.0.0.1', '10.0.2.2'].includes(host)
  const isTailnetIp = isTailscaleIpv4(host)
  const isTailnetHttpsHost = isTailscaleMagicDnsHost(host)
  if (!isLoopback && !isTailnetHttpsHost && !isTailnetIp) {
    throw new Error('Use the Mac’s Tailscale HTTPS URL ending in .ts.net, or localhost for simulator development.')
  }
  if (isTailnetIp) throw new Error('Use the Mac’s HTTPS URL ending in .ts.net for mobile connections.')
  if (isTailnetHttpsHost && parsed.protocol !== 'https:') throw new Error('Use the Tailscale .ts.net URL over HTTPS.')
  return parsed.toString().replace(/\/$/, '')
}

async function apiRequest<T>(baseUrl: string, token: string, path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(baseUrl + path, {
    ...init,
    headers: {
      Accept: 'application/json',
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
      ...init?.headers,
    },
  })
  if (!response.ok) {
    if (response.status === 401) throw new Error('The remote access token was rejected.')
    if (response.status === 403) throw new Error('Remote access is disabled on the MARS host.')
    if (response.status === 404) throw new Error('The MARS API endpoint was not found.')
    throw new Error(`The MARS API returned ${response.status}.`)
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

async function uploadTaskAttachment(baseUrl: string, token: string, taskId: string, file: PendingAttachment): Promise<SavedAttachment> {
  const form = new FormData()
  form.append('file', { uri: file.uri, name: file.name, type: file.mimeType } as unknown as Blob)
  const response = await fetch(`${baseUrl}/api/v1/tasks/${encodeURIComponent(taskId)}/attachments`, {
    method: 'POST',
    headers: { Accept: 'application/json', Authorization: `Bearer ${token}` },
    body: form,
  })
  if (!response.ok) {
    let detail = `The MARS API returned ${response.status}.`
    try {
      const payload = await response.json() as { detail?: string }
      if (payload.detail) detail = payload.detail
    } catch {
      // Keep the status-based message if the host returned a non-JSON error.
    }
    throw new Error(detail)
  }
  return response.json() as Promise<SavedAttachment>
}

async function uploadProjectFile(baseUrl: string, token: string, projectId: string, file: PendingAttachment): Promise<ProjectFile> {
  const form = new FormData()
  form.append('file', { uri: file.uri, name: file.name, type: file.mimeType } as unknown as Blob)
  const response = await fetch(`${baseUrl}/api/v1/projects/${encodeURIComponent(projectId)}/files`, {
    method: 'POST',
    headers: { Accept: 'application/json', Authorization: `Bearer ${token}` },
    body: form,
  })
  if (!response.ok) {
    let detail = `The MARS API returned ${response.status}.`
    try {
      const payload = await response.json() as { detail?: string }
      if (payload.detail) detail = payload.detail
    } catch {
      // Keep the status-based message if the host returned a non-JSON error.
    }
    throw new Error(detail)
  }
  return response.json() as Promise<ProjectFile>
}

function extensionOf(filename: string) {
  const dot = filename.lastIndexOf('.')
  return dot >= 0 ? filename.slice(dot).toLowerCase() : ''
}

function readableTime(value: string) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return 'Time unavailable'
  return date.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
}

export default function App() {
  const [loaded, setLoaded] = useState(false)
  const [baseUrl, setBaseUrl] = useState('')
  const [urlDraft, setUrlDraft] = useState('')
  const [token, setToken] = useState('')
  const [tokenDraft, setTokenDraft] = useState('')
  const [tasks, setTasks] = useState<Task[]>([])
  const [memories, setMemories] = useState<Memory[]>([])
  const [projects, setProjects] = useState<Project[]>([])
  const [approvalRequests, setApprovalRequests] = useState<ApprovalRequest[]>([])
  const [approvalMessage, setApprovalMessage] = useState('')
  const [localAlertsEnabled, setLocalAlertsEnabled] = useState(false)
  const [localAlertsWorking, setLocalAlertsWorking] = useState(false)
  const [localAlertsMessage, setLocalAlertsMessage] = useState('')
  const [remotePushToken, setRemotePushToken] = useState('')
  const [remotePushWorking, setRemotePushWorking] = useState(false)
  const [remotePushMessage, setRemotePushMessage] = useState('')
  const [selectedProjectId, setSelectedProjectId] = useState('')
  const [projectMemories, setProjectMemories] = useState<ProjectMemory[]>([])
  const [projectFiles, setProjectFiles] = useState<ProjectFile[]>([])
  const [projectFileMessage, setProjectFileMessage] = useState('')
  const [sharingProjectFileId, setSharingProjectFileId] = useState<string | null>(null)
  const [projectMemoryDraft, setProjectMemoryDraft] = useState('')
  const [editingProjectMemoryId, setEditingProjectMemoryId] = useState<string | null>(null)
  const [projectMemoryEditDraft, setProjectMemoryEditDraft] = useState('')
  const [projectMemoryMessage, setProjectMemoryMessage] = useState('')
  const [memoryDraft, setMemoryDraft] = useState('')
  const [objective, setObjective] = useState('')
  const [attachments, setAttachments] = useState<PendingAttachment[]>([])
  const [attachmentTaskId, setAttachmentTaskId] = useState<string | null>(null)
  const [connectionState, setConnectionState] = useState<'setup' | 'checking' | 'connected' | 'offline'>('setup')
  const [busy, setBusy] = useState(false)
  const [refreshing, setRefreshing] = useState(false)
  const [message, setMessage] = useState('')
  const [lastUpdated, setLastUpdated] = useState('')
  const [voiceDraft, setVoiceDraft] = useState('')
  const [voiceMessages, setVoiceMessages] = useState<VoiceMessage[]>([])
  const [voiceBusy, setVoiceBusy] = useState(false)
  const [recognizing, setRecognizing] = useState(false)
  const [voiceStatus, setVoiceStatus] = useState('')
  const [voiceLocale, setVoiceLocale] = useState<VoiceLocale>('en-IN')
  const [speakingMessageId, setSpeakingMessageId] = useState<string | null>(null)
  const scrollViewRef = useRef<ScrollViewInstance | null>(null)
  const approvalInboxOffsetRef = useRef(0)
  const handledPushResponseRef = useRef<string | null>(null)
  const recognitionLocaleRef = useRef(voiceLocale)
  const approvalBaselineReadyRef = useRef(false)
  const seenApprovalIdsRef = useRef<Set<string>>(new Set())

  useSpeechRecognitionEvent('start', () => {
    setRecognizing(true)
    setVoiceStatus('Listening on this device…')
  })
  useSpeechRecognitionEvent('end', () => setRecognizing(false))
  useSpeechRecognitionEvent('result', (event) => {
    const transcript = event.results[0]?.transcript?.trim()
    if (!transcript) return
    setVoiceDraft(transcript)
    if (event.isFinal) setVoiceStatus('Transcript ready. Review it, then tap Send to MARS.')
  })
  useSpeechRecognitionEvent('error', (event) => {
    setRecognizing(false)
    if (event.error !== 'aborted') setVoiceStatus(event.message || 'On-device speech recognition could not start.')
  })

  useEffect(() => {
    recognitionLocaleRef.current = voiceLocale
  }, [voiceLocale])

  useEffect(() => () => {
    ExpoSpeechRecognitionModule.abort()
    void Speech.stop()
  }, [])

  useEffect(() => {
    let active = true
    void (async () => {
      try {
        const [savedUrl, savedToken, savedAlertPreference, savedPushToken] = await Promise.all([
          SecureStore.getItemAsync(URL_KEY),
          SecureStore.getItemAsync(TOKEN_KEY),
          SecureStore.getItemAsync(LOCAL_APPROVAL_ALERTS_KEY),
          SecureStore.getItemAsync(REMOTE_APPROVAL_PUSH_TOKEN_KEY),
        ])
        let alertsGranted = true
        if (savedAlertPreference === 'enabled' && Platform.OS !== 'web') {
          alertsGranted = (await Notifications.getPermissionsAsync()).granted
        }
        if (active) {
          setBaseUrl(savedUrl ?? '')
          setUrlDraft(savedUrl ?? '')
          setToken(savedToken ?? '')
          setLocalAlertsEnabled(savedAlertPreference === 'enabled' && alertsGranted)
          setRemotePushToken(savedPushToken ?? '')
          if (savedAlertPreference === 'enabled' && !alertsGranted) {
            setLocalAlertsMessage('Device notification permission is off. Re-enable it in device Settings.')
            await SecureStore.deleteItemAsync(LOCAL_APPROVAL_ALERTS_KEY)
          }
        }
      } catch {
        if (active) setMessage('Secure settings could not be read on this device.')
      } finally {
        if (active) setLoaded(true)
      }
    })()
    return () => { active = false }
  }, [])

  const refresh = useCallback(async () => {
    if (!baseUrl || !token) return
    setRefreshing(true)
    try {
      await apiRequest<{ status: string }>(baseUrl, token, '/health')
      const [remoteTasks, remoteMemories, remoteProjects, remoteApprovalList] = await Promise.all([
        apiRequest<Task[]>(baseUrl, token, '/api/v1/tasks?limit=100'),
        apiRequest<Memory[]>(baseUrl, token, '/api/v1/memories?limit=500'),
        apiRequest<Project[]>(baseUrl, token, '/api/v1/projects?limit=100'),
        apiRequest<ApprovalRequest[]>(baseUrl, token, '/api/v1/approval-requests?limit=100').catch(() => null),
      ])
      const remoteApprovals = remoteApprovalList ?? []
      if (remoteApprovalList !== null) {
        const previouslySeenApprovalIds = seenApprovalIdsRef.current
        const newApprovalArrived = approvalBaselineReadyRef.current
          && remoteApprovals.some((approval) => approval.status === 'pending' && !previouslySeenApprovalIds.has(approval.id))
        if (newApprovalArrived && localAlertsEnabled && !remotePushToken) {
          void Notifications.scheduleNotificationAsync({
            content: {
              title: 'M.A.R.S approval waiting',
              body: 'Open M.A.R.S to review a request.',
              sound: 'default',
            },
            trigger: null,
          }).catch(() => setLocalAlertsMessage('The device could not show an approval alert. Check notification permissions in Settings.'))
        }
        const seenApprovalIds = new Set(seenApprovalIdsRef.current)
        remoteApprovals.forEach((approval) => seenApprovalIds.add(approval.id))
        seenApprovalIdsRef.current = seenApprovalIds
        approvalBaselineReadyRef.current = true
      }
      const activeProjectId = remoteProjects.some((project) => project.id === selectedProjectId)
        ? selectedProjectId
        : remoteProjects[0]?.id ?? ''
      let remoteProjectMemories: ProjectMemory[] = []
      let projectMemoryLoadError = ''
      let remoteProjectFiles: ProjectFile[] = []
      let projectFileLoadError = ''
      if (activeProjectId) {
        try {
          remoteProjectMemories = await apiRequest<ProjectMemory[]>(baseUrl, token, `/api/v1/projects/${encodeURIComponent(activeProjectId)}/memories?limit=200`)
        } catch (error) {
          projectMemoryLoadError = error instanceof Error ? error.message : 'Project notes could not be loaded.'
        }
        try {
          remoteProjectFiles = await apiRequest<ProjectFile[]>(baseUrl, token, `/api/v1/projects/${encodeURIComponent(activeProjectId)}/files?limit=50`)
        } catch (error) {
          projectFileLoadError = error instanceof Error ? error.message : 'Project files could not be loaded.'
        }
      }
      setTasks(remoteTasks)
      setMemories(remoteMemories)
      setProjects(remoteProjects)
      setApprovalRequests(remoteApprovals)
      setSelectedProjectId(activeProjectId)
      setProjectMemories(remoteProjectMemories)
      setProjectMemoryMessage(projectMemoryLoadError)
      setProjectFiles(remoteProjectFiles)
      setProjectFileMessage(projectFileLoadError)
      setConnectionState('connected')
      setMessage('')
      setLastUpdated(new Date().toISOString())
    } catch (error) {
      setConnectionState('offline')
      setMessage(error instanceof Error ? error.message : 'Could not reach the MARS host.')
    } finally {
      setRefreshing(false)
    }
  }, [baseUrl, token, selectedProjectId, localAlertsEnabled, remotePushToken])

  const openApprovalInboxFromPush = useCallback(async (response: Notifications.NotificationResponse) => {
    const responseKey = `${response.notification.request.identifier}:${response.actionIdentifier}`
    if (handledPushResponseRef.current === responseKey) return
    handledPushResponseRef.current = responseKey
    const data = response.notification.request.content.data
    if (!data || data.type !== 'approval.pending') {
      await Notifications.clearLastNotificationResponseAsync().catch(() => undefined)
      return
    }
    setApprovalMessage('Opened from an approval alert. Refreshing requests…')
    await refresh()
    requestAnimationFrame(() => {
      scrollViewRef.current?.scrollTo({ y: Math.max(0, approvalInboxOffsetRef.current - 16), animated: true })
    })
    await Notifications.clearLastNotificationResponseAsync().catch(() => undefined)
  }, [refresh])

  useEffect(() => {
    const subscription = Notifications.addNotificationResponseReceivedListener((response) => {
      void openApprovalInboxFromPush(response)
    })
    void Notifications.getLastNotificationResponseAsync().then((response) => {
      if (response) void openApprovalInboxFromPush(response)
    }).catch(() => undefined)
    return () => subscription.remove()
  }, [openApprovalInboxFromPush])

  useEffect(() => {
    if (!loaded || !baseUrl || !token) {
      setConnectionState('setup')
      return
    }
    void refresh()
    const timer = setInterval(() => { void refresh() }, 10000)
    return () => clearInterval(timer)
  }, [loaded, baseUrl, token, refresh])

  const saveConnection = async () => {
    try {
      const cleanUrl = validateApiUrl(urlDraft)
      const nextToken = tokenDraft.trim() || token
      if (!nextToken) throw new Error('Enter the remote access token from the MARS host.')
      const hostChanged = Boolean(baseUrl && cleanUrl !== baseUrl)
      if (hostChanged && remotePushToken && baseUrl && token) {
        await apiRequest<void>(baseUrl, token, '/api/v1/push-subscriptions', {
          method: 'DELETE',
          body: JSON.stringify({ expo_push_token: remotePushToken }),
        })
        await SecureStore.deleteItemAsync(REMOTE_APPROVAL_PUSH_TOKEN_KEY)
        setRemotePushToken('')
        setRemotePushMessage('Remote alerts were removed from the previous MARS host.')
      }
      await Promise.all([
        SecureStore.setItemAsync(URL_KEY, cleanUrl),
        SecureStore.setItemAsync(TOKEN_KEY, nextToken),
      ])
      setBaseUrl(cleanUrl)
      setUrlDraft(cleanUrl)
      setToken(nextToken)
      setTokenDraft('')
      if (hostChanged) {
        setProjects([])
        setApprovalRequests([])
        setApprovalMessage('')
        seenApprovalIdsRef.current = new Set()
        approvalBaselineReadyRef.current = false
        setSelectedProjectId('')
        setProjectMemories([])
        setProjectFiles([])
        setProjectFileMessage('')
        setVoiceMessages([])
        setVoiceDraft('')
        setVoiceStatus('')
      }
      if (hostChanged && (attachmentTaskId || attachments.length)) {
        setAttachments([])
        setAttachmentTaskId(null)
        setMessage('Connection changed. Pending attachments for the previous host were cleared.')
      } else {
        setMessage('Connection details saved securely on this device.')
      }
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Connection details could not be saved.')
    }
  }

  const forgetConnection = () => {
    Alert.alert('Remove this connection?', 'The saved host URL and token will be deleted from this device.', [
      { text: 'Keep connection', style: 'cancel' },
      {
        text: 'Remove',
        style: 'destructive',
        onPress: () => {
          void (async () => {
            try {
              if (remotePushToken && baseUrl && token) {
                await apiRequest<void>(baseUrl, token, '/api/v1/push-subscriptions', {
                  method: 'DELETE',
                  body: JSON.stringify({ expo_push_token: remotePushToken }),
                })
              }
              await Promise.all([
                SecureStore.deleteItemAsync(URL_KEY),
                SecureStore.deleteItemAsync(TOKEN_KEY),
                SecureStore.deleteItemAsync(LOCAL_APPROVAL_ALERTS_KEY),
                SecureStore.deleteItemAsync(REMOTE_APPROVAL_PUSH_TOKEN_KEY),
              ])
              setBaseUrl('')
              setUrlDraft('')
              setToken('')
              setTokenDraft('')
              setTasks([])
              setMemories([])
              setProjects([])
              setApprovalRequests([])
              setApprovalMessage('')
              setLocalAlertsEnabled(false)
              setLocalAlertsMessage('')
              setRemotePushToken('')
              setRemotePushMessage('')
              seenApprovalIdsRef.current = new Set()
              approvalBaselineReadyRef.current = false
              setSelectedProjectId('')
              setProjectMemories([])
              setProjectFiles([])
              setProjectFileMessage('')
              setProjectMemoryDraft('')
              setEditingProjectMemoryId(null)
              setProjectMemoryEditDraft('')
              setProjectMemoryMessage('')
              setVoiceMessages([])
              setVoiceDraft('')
              setVoiceStatus('')
              void Speech.stop()
              setAttachments([])
              setAttachmentTaskId(null)
              setConnectionState('setup')
              setMessage('Saved connection removed from this device.')
            } catch (error) {
              setMessage(error instanceof Error ? error.message : 'The remote alert subscription or secure connection could not be removed.')
            }
          })()
        },
      },
    ])
  }

  const addAttachment = (file: PendingAttachment) => {
    if (attachments.length >= MAX_ATTACHMENTS) {
      setMessage(`A request can include at most ${MAX_ATTACHMENTS} attachments.`)
      return
    }
    if (!ACCEPTED_EXTENSIONS.has(extensionOf(file.name))) {
      setMessage('Use a PDF, DOCX, TXT, Markdown, CSV, JSON, PNG, JPEG, HEIC, HEIF, or WebP file.')
      return
    }
    if (file.size !== undefined && file.size > MAX_ATTACHMENT_BYTES) {
      setMessage('Attachments must be 15 MB or smaller.')
      return
    }
    setAttachments((current) => [...current, file])
    setMessage('Attachment selected. It will be stored on the MARS host when you save the request.')
  }

  const pickImage = async () => {
    try {
      const result = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ['images'], allowsEditing: false, quality: 0.9 })
      if (result.canceled || !result.assets[0]) return
      const asset = result.assets[0]
      const mimeType = asset.mimeType || 'image/jpeg'
      const defaultExtension = mimeType === 'image/png' ? 'png' : mimeType === 'image/webp' ? 'webp' : mimeType === 'image/heic' ? 'heic' : 'jpg'
      const fallbackName = `image-${Date.now()}.${defaultExtension}`
      const name = asset.fileName && extensionOf(asset.fileName) ? asset.fileName : fallbackName
      addAttachment({ uri: asset.uri, name, mimeType, size: asset.fileSize })
    } catch {
      setMessage('The photo library could not open on this device.')
    }
  }

  const pickDocument = async () => {
    try {
      const result = await DocumentPicker.getDocumentAsync({ type: DOCUMENT_TYPES, copyToCacheDirectory: true, multiple: false })
      if (result.canceled || !result.assets[0]) return
      const asset = result.assets[0]
      addAttachment({
        uri: asset.uri,
        name: asset.name,
        mimeType: asset.mimeType || 'application/octet-stream',
        size: asset.size,
      })
    } catch {
      setMessage('The document picker could not open on this device.')
    }
  }

  const uploadAttachmentsForTask = async (taskId: string, files: PendingAttachment[]) => {
    for (let index = 0; index < files.length; index += 1) {
      try {
        await uploadTaskAttachment(baseUrl, token, taskId, files[index])
      } catch (error) {
        setAttachments(files.slice(index))
        setAttachmentTaskId(taskId)
        setMessage(`Request ${taskId} is saved. ${files[index].name} was not uploaded: ${error instanceof Error ? error.message : 'Upload failed.'} Retry to continue.`)
        return
      }
    }
    setAttachments([])
    setAttachmentTaskId(null)
    setMessage(files.length
      ? `Request ${taskId} and ${files.length} attachment${files.length === 1 ? '' : 's'} saved on the MARS host. Files are not sent to a model automatically.`
      : `Request ${taskId} saved on the MARS host. Execution is not enabled in this phase.`)
  }

  const retryAttachmentUploads = async () => {
    if (!attachmentTaskId || !attachments.length || !baseUrl || !token) return
    setBusy(true)
    await uploadAttachmentsForTask(attachmentTaskId, attachments)
    setBusy(false)
  }

  const createTask = async () => {
    const cleanObjective = objective.trim()
    if (!cleanObjective || !baseUrl || !token || attachmentTaskId) return
    setBusy(true)
    setMessage('')
    try {
      const created = await apiRequest<Task>(baseUrl, token, '/api/v1/tasks', {
        method: 'POST',
        body: JSON.stringify({ objective: cleanObjective }),
      })
      setTasks((current) => [created, ...current.filter((task) => task.id !== created.id)])
      setObjective('')
      if (attachments.length) {
        setAttachmentTaskId(created.id)
        await uploadAttachmentsForTask(created.id, attachments)
      } else {
        setMessage(`Request ${created.id} saved on the MARS host. Execution is not enabled in this phase.`)
      }
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'The request could not be saved.')
    } finally {
      setBusy(false)
    }
  }

  const cancelTask = async (task: Task) => {
    if (!baseUrl || !token || task.status !== 'queued') return
    setBusy(true)
    setMessage('')
    try {
      const cancelled = await apiRequest<Task>(baseUrl, token, `/api/v1/tasks/${encodeURIComponent(task.id)}/cancel`, { method: 'POST' })
      setTasks((current) => current.map((item) => item.id === task.id ? cancelled : item))
      setMessage('Queued request cancelled.')
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'The request could not be cancelled.')
    } finally {
      setBusy(false)
    }
  }

  const addMemory = async () => {
    const text = memoryDraft.trim()
    if (!text || !token || busy) return
    setBusy(true)
    setMessage('')
    try {
      const memory = await apiRequest<Memory>(baseUrl, token, '/api/v1/memories', {
        method: 'POST',
        body: JSON.stringify({ text }),
      })
      setMemories((current) => [memory, ...current.filter((entry) => entry.id !== memory.id)])
      setMemoryDraft('')
      setMessage('Preference saved to your MARS host. It is not sent to a model automatically.')
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'The preference could not be saved.')
    } finally {
      setBusy(false)
    }
  }

  const removeMemory = async (memory: Memory) => {
    if (!token || busy) return
    setBusy(true)
    setMessage('')
    try {
      await apiRequest<void>(baseUrl, token, `/api/v1/memories/${encodeURIComponent(memory.id)}`, { method: 'DELETE' })
      setMemories((current) => current.filter((entry) => entry.id !== memory.id))
      setMessage('Preference removed from your MARS host and connected desktop.')
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'The preference could not be removed.')
    } finally {
      setBusy(false)
    }
  }

  const saveProjectMemory = async () => {
    const text = projectMemoryDraft.trim()
    if (!text || !selectedProjectId || !token || busy) return
    setBusy(true)
    setProjectMemoryMessage('')
    try {
      const saved = await apiRequest<ProjectMemory>(baseUrl, token, `/api/v1/projects/${encodeURIComponent(selectedProjectId)}/memories`, {
        method: 'POST',
        body: JSON.stringify({ text }),
      })
      setProjectMemories((current) => [saved, ...current.filter((entry) => entry.id !== saved.id)])
      setProjectMemoryDraft('')
      setProjectMemoryMessage('Note saved to this project on your MARS host.')
    } catch (error) {
      setProjectMemoryMessage(error instanceof Error ? error.message : 'The project note could not be saved.')
    } finally {
      setBusy(false)
    }
  }

  const updateProjectMemory = async (memory: ProjectMemory) => {
    const text = projectMemoryEditDraft.trim()
    if (!text || !selectedProjectId || !token || busy) return
    setBusy(true)
    setProjectMemoryMessage('')
    try {
      const updated = await apiRequest<ProjectMemory>(baseUrl, token, `/api/v1/projects/${encodeURIComponent(selectedProjectId)}/memories/${encodeURIComponent(memory.id)}`, {
        method: 'PATCH',
        body: JSON.stringify({ text }),
      })
      setProjectMemories((current) => current.map((entry) => entry.id === updated.id ? updated : entry).sort((a, b) => b.updated_at.localeCompare(a.updated_at)))
      setEditingProjectMemoryId(null)
      setProjectMemoryEditDraft('')
      setProjectMemoryMessage('Project note updated on your MARS host.')
    } catch (error) {
      setProjectMemoryMessage(error instanceof Error ? error.message : 'The project note could not be updated.')
    } finally {
      setBusy(false)
    }
  }

  const deleteProjectMemory = async (memory: ProjectMemory) => {
    if (!selectedProjectId || !token || busy) return
    setBusy(true)
    setProjectMemoryMessage('')
    try {
      await apiRequest<void>(baseUrl, token, `/api/v1/projects/${encodeURIComponent(selectedProjectId)}/memories/${encodeURIComponent(memory.id)}`, { method: 'DELETE' })
      setProjectMemories((current) => current.filter((entry) => entry.id !== memory.id))
      if (editingProjectMemoryId === memory.id) {
        setEditingProjectMemoryId(null)
        setProjectMemoryEditDraft('')
      }
      setProjectMemoryMessage('Project note removed from your MARS host.')
    } catch (error) {
      setProjectMemoryMessage(error instanceof Error ? error.message : 'The project note could not be removed.')
    } finally {
      setBusy(false)
    }
  }

  const uploadProjectDocument = async () => {
    if (!selectedProjectId || !token || busy || projects.find((project) => project.id === selectedProjectId)?.status !== 'active') return
    setBusy(true)
    setProjectFileMessage('')
    try {
      const result = await DocumentPicker.getDocumentAsync({
        type: [
          'application/pdf',
          'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
          'text/plain',
          'text/markdown',
          'text/csv',
          'application/json',
          'image/png',
          'image/jpeg',
          'image/heic',
          'image/heif',
          'image/webp',
        ],
        copyToCacheDirectory: true,
        multiple: false,
      })
      if (result.canceled || !result.assets[0]) return
      const asset = result.assets[0]
      if (asset.size !== undefined && asset.size > MAX_PROJECT_FILE_BYTES) {
        setProjectFileMessage('Project files must be 15 MB or smaller.')
        return
      }
      const saved = await uploadProjectFile(baseUrl, token, selectedProjectId, {
        uri: asset.uri,
        name: asset.name,
        mimeType: asset.mimeType || 'application/octet-stream',
        size: asset.size,
      })
      setProjectFiles((current) => [saved, ...current.filter((file) => file.id !== saved.id)])
      setProjectFileMessage(`${saved.filename} uploaded to this project on your MARS host.`)
    } catch (error) {
      setProjectFileMessage(error instanceof Error ? error.message : 'The project file could not be uploaded.')
    } finally {
      setBusy(false)
    }
  }

  const shareProjectFile = async (file: ProjectFile) => {
    if (!baseUrl || !token || Platform.OS === 'web') {
      setProjectFileMessage('Opening project files is available in the iOS or Android app.')
      return
    }
    setSharingProjectFileId(file.id)
    setProjectFileMessage('Downloading file from your MARS host…')
    try {
      if (!FileSystem.cacheDirectory) throw new Error('Device storage is unavailable.')
      if (!(await Sharing.isAvailableAsync())) throw new Error('The system share sheet is unavailable on this device.')
      const safeName = file.filename.replace(/[^A-Za-z0-9._-]/g, '_').slice(-120)
      const destination = `${FileSystem.cacheDirectory}mars-${file.id}-${safeName}`
      const download = await FileSystem.downloadAsync(
        `${baseUrl}/api/v1/projects/${encodeURIComponent(file.project_id)}/files/${encodeURIComponent(file.id)}/download`,
        destination,
        { headers: { Authorization: `Bearer ${token}` } },
      )
      if (download.status < 200 || download.status >= 300) {
        throw new Error(`The MARS host could not download this file (HTTP ${download.status}).`)
      }
      await Sharing.shareAsync(download.uri, { mimeType: file.media_type, dialogTitle: file.filename })
      setProjectFileMessage(`${file.filename} opened in the system share sheet.`)
    } catch (error) {
      setProjectFileMessage(error instanceof Error ? error.message : 'The project file could not be opened.')
    } finally {
      setSharingProjectFileId(null)
    }
  }

  const removeProjectFile = (file: ProjectFile) => {
    Alert.alert('Delete this project file?', `${file.filename} will be removed from your MARS host.`, [
      { text: 'Keep file', style: 'cancel' },
      {
        text: 'Delete',
        style: 'destructive',
        onPress: () => {
          void (async () => {
            setBusy(true)
            setProjectFileMessage('')
            try {
              await apiRequest<void>(baseUrl, token, `/api/v1/projects/${encodeURIComponent(file.project_id)}/files/${encodeURIComponent(file.id)}`, { method: 'DELETE' })
              setProjectFiles((current) => current.filter((entry) => entry.id !== file.id))
              setProjectFileMessage(`${file.filename} removed from this project.`)
            } catch (error) {
              setProjectFileMessage(error instanceof Error ? error.message : 'The project file could not be removed.')
            } finally {
              setBusy(false)
            }
          })()
        },
      },
    ])
  }

  const decideApproval = async (approval: ApprovalRequest, decision: 'approve' | 'reject') => {
    if (!token || busy || approval.status !== 'pending') return
    setBusy(true)
    setApprovalMessage('')
    try {
      const updated = await apiRequest<ApprovalRequest>(baseUrl, token, `/api/v1/approval-requests/${encodeURIComponent(approval.id)}/${decision}`, { method: 'POST' })
      setApprovalRequests((current) => current.map((entry) => entry.id === updated.id ? updated : entry))
      setApprovalMessage(decision === 'approve'
        ? 'Approval recorded. No action runs automatically in this phase.'
        : 'Approval rejected and recorded.')
    } catch (error) {
      setApprovalMessage(error instanceof Error ? error.message : 'The approval could not be updated.')
    } finally {
      setBusy(false)
    }
  }

  const enableLocalApprovalAlerts = async () => {
    if (Platform.OS === 'web') {
      setLocalAlertsMessage('On-device approval alerts are available in the iOS or Android app.')
      return
    }
    if (!baseUrl || !token || connectionState !== 'connected') {
      setLocalAlertsMessage('Connect to your MARS host before enabling approval alerts.')
      return
    }
    setLocalAlertsWorking(true)
    setLocalAlertsMessage('')
    try {
      if (Platform.OS === 'android') {
        await Notifications.setNotificationChannelAsync('default', {
          name: 'M.A.R.S approvals',
          importance: Notifications.AndroidImportance.DEFAULT,
          vibrationPattern: [0, 180, 120, 180],
          lightColor: '#b5c7a7',
        })
      }
      const currentPermission = await Notifications.getPermissionsAsync()
      const permission = currentPermission.granted
        ? currentPermission
        : await Notifications.requestPermissionsAsync()
      if (!permission.granted) {
        setLocalAlertsMessage('Notification permission was not granted. You can change it in device Settings.')
        return
      }
      await SecureStore.setItemAsync(LOCAL_APPROVAL_ALERTS_KEY, 'enabled')
      setLocalAlertsEnabled(true)
      setLocalAlertsMessage('On-device alerts are enabled. M.A.R.S checks for new requests while this app is open.')
    } catch (error) {
      setLocalAlertsMessage(error instanceof Error ? error.message : 'On-device alerts could not be enabled.')
    } finally {
      setLocalAlertsWorking(false)
    }
  }

  const disableLocalApprovalAlerts = async () => {
    setLocalAlertsWorking(true)
    try {
      await SecureStore.deleteItemAsync(LOCAL_APPROVAL_ALERTS_KEY)
      setLocalAlertsEnabled(false)
      setLocalAlertsMessage('On-device approval alerts are disabled.')
    } catch {
      setLocalAlertsMessage('The alert preference could not be removed from this device.')
    } finally {
      setLocalAlertsWorking(false)
    }
  }

  const enableRemoteApprovalPush = async () => {
    if (Platform.OS === 'web') {
      setRemotePushMessage('Remote approval alerts are available in the iOS or Android app.')
      return
    }
    if (!EAS_PROJECT_ID) {
      setRemotePushMessage('Remote push needs an EAS project ID and configured Apple/Google push credentials.')
      return
    }
    if (!baseUrl || !token || connectionState !== 'connected') {
      setRemotePushMessage('Connect to your MARS host before enabling remote alerts.')
      return
    }
    setRemotePushWorking(true)
    setRemotePushMessage('')
    let registeredToken = ''
    try {
      if (Platform.OS === 'android') {
        await Notifications.setNotificationChannelAsync('default', {
          name: 'M.A.R.S approvals',
          importance: Notifications.AndroidImportance.DEFAULT,
          vibrationPattern: [0, 180, 120, 180],
          lightColor: '#b5c7a7',
        })
      }
      const currentPermission = await Notifications.getPermissionsAsync()
      const permission = currentPermission.granted
        ? currentPermission
        : await Notifications.requestPermissionsAsync()
      if (!permission.granted) {
        setRemotePushMessage('Notification permission was not granted. You can change it in device Settings.')
        return
      }
      registeredToken = (await Notifications.getExpoPushTokenAsync({ projectId: EAS_PROJECT_ID })).data
      await apiRequest<{ enabled: boolean }>(baseUrl, token, '/api/v1/push-subscriptions', {
        method: 'POST',
        body: JSON.stringify({ expo_push_token: registeredToken }),
      })
      try {
        await SecureStore.setItemAsync(REMOTE_APPROVAL_PUSH_TOKEN_KEY, registeredToken)
        await SecureStore.deleteItemAsync(LOCAL_APPROVAL_ALERTS_KEY)
      } catch (storageError) {
        await apiRequest<void>(baseUrl, token, '/api/v1/push-subscriptions', {
          method: 'DELETE',
          body: JSON.stringify({ expo_push_token: registeredToken }),
        }).catch(() => undefined)
        await SecureStore.deleteItemAsync(REMOTE_APPROVAL_PUSH_TOKEN_KEY).catch(() => undefined)
        throw storageError
      }
      setRemotePushToken(registeredToken)
      setLocalAlertsEnabled(false)
      setLocalAlertsMessage('')
      setRemotePushMessage('Remote alerts enabled. Expo receives your push token and a generic notice; request titles and details stay on your MARS host.')
    } catch (error) {
      setRemotePushMessage(error instanceof Error ? error.message : 'Remote approval alerts could not be enabled.')
    } finally {
      setRemotePushWorking(false)
    }
  }

  const disableRemoteApprovalPush = async () => {
    if (!remotePushToken || !baseUrl || !token || remotePushWorking) return
    setRemotePushWorking(true)
    setRemotePushMessage('')
    try {
      await apiRequest<void>(baseUrl, token, '/api/v1/push-subscriptions', {
        method: 'DELETE',
        body: JSON.stringify({ expo_push_token: remotePushToken }),
      })
      await SecureStore.deleteItemAsync(REMOTE_APPROVAL_PUSH_TOKEN_KEY)
      setRemotePushToken('')
      setRemotePushMessage('Remote approval alerts are disabled on this MARS host.')
    } catch (error) {
      setRemotePushMessage(error instanceof Error ? error.message : 'The remote alert subscription could not be removed.')
    } finally {
      setRemotePushWorking(false)
    }
  }

  const startSpeechCapture = async () => {
    setVoiceStatus('')
    if (Platform.OS === 'web') {
      setVoiceStatus('On-device dictation is available in the iOS or Android app. Type your message in this preview.')
      return
    }
    if (!ExpoSpeechRecognitionModule.isRecognitionAvailable()) {
      setVoiceStatus('On-device speech recognition is unavailable for this language on this device.')
      return
    }
    try {
      const permission = await ExpoSpeechRecognitionModule.requestMicrophonePermissionsAsync()
      if (!permission.granted) {
        setVoiceStatus('Allow microphone access in device settings to dictate a message.')
        return
      }
      setVoiceDraft('')
      ExpoSpeechRecognitionModule.start({
        lang: recognitionLocaleRef.current,
        interimResults: true,
        continuous: false,
        requiresOnDeviceRecognition: true,
      })
    } catch {
      setVoiceStatus('On-device speech recognition could not start. You can type your message instead.')
    }
  }

  const stopSpeechCapture = () => {
    ExpoSpeechRecognitionModule.stop()
  }

  const sendVoiceMessage = async () => {
    const text = voiceDraft.trim()
    if (!text || !baseUrl || !token || voiceBusy || recognizing) return
    setVoiceBusy(true)
    setVoiceStatus('Sending your submitted message…')
    try {
      const recentMessages = voiceMessages.slice(-8).map((entry) => {
        const label = entry.role === 'assistant' ? 'M.A.R.S' : 'User'
        return `${label}: ${entry.text.slice(0, 1000)}`
      })
      const prompt = [
        'You are M.A.R.S, a helpful personal AI assistant. Reply naturally and concisely. You have no tools in this conversation. Never claim that you performed an external action, changed a file, or executed a task. Explain when a request needs a capability that is not connected.',
        recentMessages.length ? `Recent conversation:\n${recentMessages.join('\n')}` : '',
        `Current user message:\n${text.slice(0, 3000)}`,
      ].filter(Boolean).join('\n\n')
      const response = await apiRequest<VoiceGeneration>(baseUrl, token, '/api/v1/models/generate', {
        method: 'POST',
        body: JSON.stringify({ prompt, max_output_tokens: 512, purpose: 'voice' }),
      })
      const userMessage: VoiceMessage = { id: `user-${Date.now()}`, role: 'user', text }
      const assistantMessage: VoiceMessage = {
        id: `assistant-${Date.now()}`,
        role: 'assistant',
        text: response.text,
        provider: response.provider,
        model: response.model,
      }
      setVoiceMessages((current) => [...current, userMessage, assistantMessage].slice(-100))
      setVoiceDraft('')
      setVoiceStatus(`Answered by ${response.provider} · ${response.model}`)
    } catch (error) {
      setVoiceStatus(error instanceof Error ? error.message : 'MARS could not answer. Check the host and model provider status.')
    } finally {
      setVoiceBusy(false)
    }
  }

  const readVoiceMessage = (entry: VoiceMessage) => {
    if (speakingMessageId === entry.id) {
      void Speech.stop()
      setSpeakingMessageId(null)
      return
    }
    void Speech.stop().then(() => {
      setSpeakingMessageId(entry.id)
      Speech.speak(entry.text, {
        language: voiceLocale,
        onDone: () => setSpeakingMessageId(null),
        onStopped: () => setSpeakingMessageId(null),
        onError: () => setSpeakingMessageId(null),
      })
    })
  }

  const connected = connectionState === 'connected'
  const pendingApprovals = approvalRequests.filter((approval) => approval.status === 'pending')

  return (
    <SafePage>
      <StatusBar style="light" />
      <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={styles.flex}>
        <ScrollView
          ref={scrollViewRef}
          contentContainerStyle={styles.page}
          keyboardShouldPersistTaps="handled"
          refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => void refresh()} tintColor="#c6d6b7" />}
        >
          <View style={styles.header}>
            <View>
              <Text style={styles.wordmark}>M.A.R.S</Text>
              <Text style={styles.kicker}>PERSONAL INTELLIGENCE</Text>
            </View>
            <View style={[styles.connectionBadge, connected ? styles.connectionOn : connectionState === 'offline' ? styles.connectionOff : null]}>
              <View style={[styles.dot, connected ? styles.dotOn : connectionState === 'offline' ? styles.dotOff : null]} />
              <Text style={styles.connectionText}>{connected ? 'CONNECTED' : connectionState === 'offline' ? 'OFFLINE' : 'SETUP'}</Text>
            </View>
          </View>

          <Text style={styles.eyebrow}>REMOTE CONTROL</Text>
          <Text style={styles.title}>Your host, in reach.</Text>
          <Text style={styles.subtitle}>Connect through your private Tailscale network to review and manage local requests.</Text>

          <View style={styles.card}>
            <View style={styles.cardHeadingRow}>
              <View><Text style={styles.cardTitle}>Host connection</Text><Text style={styles.cardSubtitle}>The token stays in device secure storage.</Text></View>
              {token ? <Text style={styles.secureLabel}>SECURE TOKEN SAVED</Text> : null}
            </View>
            <Text style={styles.fieldLabel}>Tailscale host URL</Text>
            <TextInput
              autoCapitalize="none"
              autoCorrect={false}
              keyboardType="url"
              onChangeText={setUrlDraft}
              placeholder="https://mars.your-tailnet.ts.net"
              placeholderTextColor="#81877d"
              style={styles.input}
              value={urlDraft}
            />
            <Text style={styles.fieldLabel}>Remote access token</Text>
            <TextInput
              autoCapitalize="none"
              autoCorrect={false}
              onChangeText={setTokenDraft}
              placeholder={token ? 'Saved securely · leave blank to keep' : 'Paste the token from your host'}
              placeholderTextColor="#81877d"
              secureTextEntry
              style={styles.input}
              value={tokenDraft}
            />
            <View style={styles.connectionActions}>
              <Pressable accessibilityRole="button" disabled={busy} onPress={() => void saveConnection()} style={[styles.primaryButton, busy && styles.disabledButton]}><Text style={styles.primaryButtonText}>Save connection</Text></Pressable>
              {token ? <Pressable accessibilityRole="button" disabled={busy} onPress={forgetConnection} style={[styles.secondaryButton, busy && styles.disabledButton]}><Text style={styles.secondaryButtonText}>Forget</Text></Pressable> : null}
            </View>
          </View>

          <View style={styles.sectionHeading}>
            <View><Text style={styles.sectionTitle}>Voice & text</Text><Text style={styles.sectionSubtitle}>On-device dictation with explicit-submit replies</Text></View>
            {voiceMessages.length ? <Pressable accessibilityRole="button" disabled={voiceBusy} onPress={() => { setVoiceMessages([]); setVoiceStatus('Local conversation history cleared.') }} style={styles.refreshButton}><Text style={styles.refreshButtonText}>Clear</Text></Pressable> : null}
          </View>
          <View style={styles.card}>
            <Text style={styles.fieldLabel}>Dictation language</Text>
            <View style={styles.voiceLanguages}>{([
              ['en-IN', 'English · India'],
              ['hi-IN', 'हिंदी'],
              ['en-US', 'English · US'],
            ] as const).map(([locale, label]) => <Pressable accessibilityRole="button" accessibilityState={{ selected: voiceLocale === locale }} key={locale} onPress={() => setVoiceLocale(locale)} style={[styles.voiceLanguage, voiceLocale === locale && styles.voiceLanguageSelected]}><Text style={[styles.voiceLanguageText, voiceLocale === locale && styles.voiceLanguageTextSelected]}>{label}</Text></Pressable>)}</View>
            <TextInput
              accessibilityLabel="Message MARS"
              editable={!voiceBusy && !recognizing}
              maxLength={3000}
              multiline
              onChangeText={setVoiceDraft}
              placeholder="Type a message or dictate it…"
              placeholderTextColor="#81877d"
              style={[styles.input, styles.voiceInput]}
              value={voiceDraft}
            />
            <View style={styles.voiceActions}>
              <Pressable accessibilityRole="button" disabled={voiceBusy} onPress={() => recognizing ? stopSpeechCapture() : void startSpeechCapture()} style={[styles.voiceMicButton, voiceBusy && styles.disabledButton]}><Text style={styles.voiceMicButtonText}>{recognizing ? 'Stop dictation' : 'Dictate'}</Text></Pressable>
              <Pressable accessibilityRole="button" disabled={!voiceDraft.trim() || !connected || voiceBusy || recognizing} onPress={() => void sendVoiceMessage()} style={[styles.primaryButton, styles.voiceSendButton, (!voiceDraft.trim() || !connected || voiceBusy || recognizing) && styles.disabledButton]}><Text style={styles.primaryButtonText}>{voiceBusy ? 'Waiting…' : 'Send to MARS'}</Text></Pressable>
            </View>
            <Text style={styles.voicePrivacy}>Speech is transcribed on this device. Only after you tap Send, the message and up to 8 recent chat messages go to Gemini, or Groq when its fallback is enabled. Conversation history stays in this app session.</Text>
            {voiceStatus ? <Text accessibilityLiveRegion="polite" style={styles.voiceStatus}>{voiceStatus}</Text> : null}
            {voiceMessages.map((entry) => <View key={entry.id} style={[styles.voiceBubble, entry.role === 'user' ? styles.voiceBubbleUser : styles.voiceBubbleAssistant]}>
              <View style={styles.voiceBubbleHeading}><Text style={styles.voiceBubbleRole}>{entry.role === 'assistant' ? `M.A.R.S${entry.provider ? ` · ${entry.provider}` : ''}` : 'YOU'}</Text>{entry.role === 'assistant' ? <Pressable accessibilityRole="button" onPress={() => readVoiceMessage(entry)}><Text style={styles.voiceReadButton}>{speakingMessageId === entry.id ? 'Stop' : 'Read aloud'}</Text></Pressable> : null}</View>
              <Text style={styles.voiceBubbleText}>{entry.text}</Text>
            </View>)}
            {!voiceMessages.length ? <Text style={styles.voiceEmpty}>Your submitted chat history will appear here. Dictated text stays in the draft until you send it.</Text> : null}
          </View>

          <View style={styles.sectionHeading}>
            <View><Text style={styles.sectionTitle}>Shared preferences</Text><Text style={styles.sectionSubtitle}>{memories.length} saved on your MARS host</Text></View>
          </View>
          <View style={styles.card}>
            <Text style={styles.fieldLabel}>Personal context</Text>
            <TextInput
              editable={Boolean(token) && !busy}
              maxLength={2000}
              multiline
              onChangeText={setMemoryDraft}
              placeholder="For example, keep project updates concise…"
              placeholderTextColor="#81877d"
              style={[styles.input, styles.memoryInput]}
              value={memoryDraft}
            />
            <Pressable accessibilityRole="button" disabled={!memoryDraft.trim() || !token || busy} onPress={() => void addMemory()} style={[styles.primaryButton, styles.submitButton, (!memoryDraft.trim() || !token || busy) && styles.disabledButton]}><Text style={styles.primaryButtonText}>Save preference</Text></Pressable>
            <Text style={styles.memoryPrivacy}>Shared with the connected desktop. Stored on your host and not sent to a model automatically.</Text>
            {memories.map((memory) => <View key={memory.id} style={styles.memoryRow}>
              <Text style={styles.memoryText}>{memory.text}</Text>
              <Pressable accessibilityRole="button" disabled={busy} onPress={() => void removeMemory(memory)}><Text style={styles.removeAttachmentText}>Remove</Text></Pressable>
            </View>)}
            {!memories.length ? <Text style={styles.memoryEmpty}>No shared preferences saved yet.</Text> : null}
          </View>

          <View style={styles.sectionHeading}>
            <View><Text style={styles.sectionTitle}>Project memories</Text><Text style={styles.sectionSubtitle}>{projects.length ? `${projectMemories.length} notes for this project` : 'Projects from your MARS host'}</Text></View>
          </View>
          <View style={styles.card}>
            {projects.length ? <>
              <Text style={styles.fieldLabel}>Project</Text>
              <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.projectChoices}>
                {projects.map((project) => <Pressable accessibilityRole="button" accessibilityState={{ selected: selectedProjectId === project.id }} key={project.id} onPress={() => { setSelectedProjectId(project.id); setProjectMemories([]); setProjectFiles([]); setProjectFileMessage(''); setEditingProjectMemoryId(null); setProjectMemoryEditDraft(''); setProjectMemoryMessage('') }} style={[styles.projectChoice, selectedProjectId === project.id && styles.projectChoiceSelected]}><Text numberOfLines={1} style={[styles.projectChoiceText, selectedProjectId === project.id && styles.projectChoiceTextSelected]}>{project.name}{project.status === 'archived' ? ' · archived' : ''}</Text></Pressable>)}
              </ScrollView>
              <Text style={styles.fieldLabel}>Add project context</Text>
              <TextInput
                editable={Boolean(token) && !busy && projects.find((project) => project.id === selectedProjectId)?.status === 'active'}
                maxLength={2000}
                multiline
                onChangeText={setProjectMemoryDraft}
                placeholder="Record a decision or useful project detail…"
                placeholderTextColor="#81877d"
                style={[styles.input, styles.projectMemoryInput]}
                value={projectMemoryDraft}
              />
              <Pressable accessibilityRole="button" disabled={!projectMemoryDraft.trim() || !token || busy || projects.find((project) => project.id === selectedProjectId)?.status !== 'active'} onPress={() => void saveProjectMemory()} style={[styles.primaryButton, styles.submitButton, (!projectMemoryDraft.trim() || !token || busy || projects.find((project) => project.id === selectedProjectId)?.status !== 'active') && styles.disabledButton]}><Text style={styles.primaryButtonText}>{busy ? 'Saving…' : 'Save project note'}</Text></Pressable>
              <Text style={styles.memoryPrivacy}>Project notes stay on your host and are not added to Voice Centre prompts or sent to model providers.</Text>
              {projectMemoryMessage ? <Text accessibilityLiveRegion="polite" style={styles.projectMemoryStatus}>{projectMemoryMessage}</Text> : null}
              {projectMemories.map((entry) => <View key={entry.id} style={styles.projectMemoryRow}>
                {editingProjectMemoryId === entry.id ? <>
                  <TextInput editable={!busy} maxLength={2000} multiline onChangeText={setProjectMemoryEditDraft} style={[styles.input, styles.projectMemoryEdit]} value={projectMemoryEditDraft} />
                  <View style={styles.projectMemoryActions}><Pressable accessibilityRole="button" disabled={!projectMemoryEditDraft.trim() || busy} onPress={() => void updateProjectMemory(entry)}><Text style={styles.projectMemoryActionText}>Save</Text></Pressable><Pressable accessibilityRole="button" disabled={busy} onPress={() => { setEditingProjectMemoryId(null); setProjectMemoryEditDraft('') }}><Text style={styles.removeAttachmentText}>Cancel</Text></Pressable></View>
                </> : <>
                  <Text style={styles.memoryText}>{entry.text}</Text>
                  <View style={styles.projectMemoryActions}><Pressable accessibilityRole="button" disabled={busy} onPress={() => { setEditingProjectMemoryId(entry.id); setProjectMemoryEditDraft(entry.text) }}><Text style={styles.projectMemoryActionText}>Edit</Text></Pressable><Pressable accessibilityRole="button" disabled={busy} onPress={() => void deleteProjectMemory(entry)}><Text style={styles.removeAttachmentText}>Remove</Text></Pressable></View>
                </>}
              </View>)}
              {!projectMemories.length ? <Text style={styles.memoryEmpty}>No project notes saved yet.</Text> : null}
              <View style={styles.projectFilesHeading}>
                <View><Text style={styles.projectFilesTitle}>Project files</Text><Text style={styles.projectFilesSubtitle}>{projectFiles.length} stored on your MARS host</Text></View>
                <Pressable accessibilityRole="button" disabled={!token || busy || projects.find((project) => project.id === selectedProjectId)?.status !== 'active'} onPress={() => void uploadProjectDocument()} style={[styles.projectFileUpload, (!token || busy || projects.find((project) => project.id === selectedProjectId)?.status !== 'active') && styles.disabledButton]}><Text style={styles.projectFileUploadText}>{busy ? 'Working…' : 'Upload file'}</Text></Pressable>
              </View>
              {projectFileMessage ? <Text accessibilityLiveRegion="polite" style={styles.projectMemoryStatus}>{projectFileMessage}</Text> : null}
              {projectFiles.map((file) => <View key={file.id} style={styles.projectFileRow}>
                <View style={styles.projectFileCopy}>
                  <Text numberOfLines={2} style={styles.projectFileName}>{file.filename}</Text>
                  <Text style={styles.projectFileMeta}>{(file.size_bytes / (1024 * 1024)).toFixed(1)} MB · {readableTime(file.created_at)}</Text>
                </View>
                {Platform.OS !== 'web' ? <Pressable accessibilityRole="button" disabled={sharingProjectFileId !== null || busy} onPress={() => void shareProjectFile(file)}><Text style={styles.projectFileAction}>{sharingProjectFileId === file.id ? 'Opening…' : 'Open'}</Text></Pressable> : null}
                <Pressable accessibilityRole="button" disabled={busy || !token} onPress={() => removeProjectFile(file)}><Text style={styles.removeAttachmentText}>Remove</Text></Pressable>
              </View>)}
              {!projectFiles.length ? <Text style={styles.memoryEmpty}>No files saved in this project yet.</Text> : null}
              <Text style={styles.memoryPrivacy}>Project files stay on your MARS host and are not sent to a model automatically. Up to 50 files per project, 15 MB each.</Text>
            </> : <View style={styles.projectMemoryEmpty}><Text style={styles.emptyTitle}>No projects on this host</Text><Text style={styles.emptyText}>Create a project in Workspace to keep its decisions and context together.</Text></View>}
          </View>

          <View
            style={styles.sectionHeading}
            onLayout={(event) => { approvalInboxOffsetRef.current = event.nativeEvent.layout.y }}
          >
            <View><Text style={styles.sectionTitle}>Approval inbox</Text><Text style={styles.sectionSubtitle}>{connected ? `${pendingApprovals.length} pending · refreshes with your host` : 'Connect your MARS host to load approvals'}</Text></View>
          </View>
          <View style={styles.card}>
            {approvalMessage ? <Text accessibilityLiveRegion="polite" style={styles.approvalStatus}>{approvalMessage}</Text> : null}
            <View style={styles.localAlertsRow}>
              <View style={styles.localAlertsCopy}>
                <Text style={styles.localAlertsTitle}>Remote push alerts</Text>
                <Text style={styles.localAlertsDescription}>{remotePushToken ? 'Enabled for this device. Expo receives the token and generic alert; titles and details stay on your host.' : EAS_PROJECT_ID ? 'Expo will receive your device token and a generic alert. Request titles and details stay on your MARS host.' : 'Add an EAS project ID and configure Apple/Google push credentials to enable remote alerts.'}</Text>
              </View>
              <Pressable accessibilityRole="button" disabled={remotePushWorking || Platform.OS === 'web' || (!connected && !remotePushToken) || (!EAS_PROJECT_ID && !remotePushToken)} onPress={() => void (remotePushToken ? disableRemoteApprovalPush() : enableRemoteApprovalPush())} style={[styles.localAlertsButton, ((!connected && !remotePushToken) || (!EAS_PROJECT_ID && !remotePushToken) || Platform.OS === 'web' || remotePushWorking) && styles.disabledButton]}>
                <Text style={styles.localAlertsButtonText}>{remotePushWorking ? 'Saving…' : remotePushToken ? 'Disable' : 'Enable'}</Text>
              </Pressable>
            </View>
            {remotePushMessage ? <Text accessibilityLiveRegion="polite" style={styles.approvalStatus}>{remotePushMessage}</Text> : null}
            <View style={styles.localAlertsRow}>
              <View style={styles.localAlertsCopy}>
                <Text style={styles.localAlertsTitle}>On-device alerts</Text>
                <Text style={styles.localAlertsDescription}>{remotePushToken ? 'Remote push is enabled for this device.' : Platform.OS === 'web' ? 'Available in the iOS or Android app.' : localAlertsEnabled ? 'Checks for new requests while this app is open.' : 'Get a device alert when a new request appears while the app is checking.'}</Text>
              </View>
              <Pressable accessibilityRole="button" disabled={localAlertsWorking || Boolean(remotePushToken) || (Platform.OS === 'web' || (!connected && !localAlertsEnabled))} onPress={() => void (localAlertsEnabled ? disableLocalApprovalAlerts() : enableLocalApprovalAlerts())} style={[styles.localAlertsButton, (!connected && !localAlertsEnabled || Platform.OS === 'web' || localAlertsWorking || Boolean(remotePushToken)) && styles.disabledButton]}>
                <Text style={styles.localAlertsButtonText}>{localAlertsWorking ? 'Saving…' : localAlertsEnabled ? 'Disable' : 'Enable'}</Text>
              </Pressable>
            </View>
            {localAlertsMessage ? <Text accessibilityLiveRegion="polite" style={styles.approvalStatus}>{localAlertsMessage}</Text> : null}
            {pendingApprovals.map((approval) => <View key={approval.id} style={styles.approvalCard}>
              <View style={styles.approvalHeading}><Text style={styles.approvalTitle}>{approval.title}</Text><Text style={styles.approvalBadge}>REVIEW</Text></View>
              <Text style={styles.approvalDetail}>{approval.detail || 'No additional details were provided.'}</Text>
              <Text style={styles.approvalMeta}>{approval.source}{approval.task_id ? ` · ${approval.task_id}` : ''} · {readableTime(approval.created_at)}</Text>
              <View style={styles.approvalActions}><Pressable accessibilityRole="button" disabled={!token || busy} onPress={() => void decideApproval(approval, 'reject')} style={styles.approvalReject}><Text style={styles.approvalRejectText}>{busy ? 'Working…' : 'Reject'}</Text></Pressable><Pressable accessibilityRole="button" disabled={!token || busy} onPress={() => void decideApproval(approval, 'approve')} style={styles.approvalApprove}><Text style={styles.approvalApproveText}>{busy ? 'Working…' : 'Approve'}</Text></Pressable></View>
            </View>)}
            {!pendingApprovals.length ? <View style={styles.emptyCard}><Text style={styles.emptyTitle}>{connected ? 'No approvals waiting' : 'Approval inbox unavailable'}</Text><Text style={styles.emptyText}>{connected ? 'Requests from connected services will appear here. Decisions are recorded, but actions do not execute in this phase.' : 'Connect the host URL and token to review approval requests.'}</Text></View> : null}
          </View>

          <View style={styles.sectionHeading}>
            <View><Text style={styles.sectionTitle}>Requests</Text><Text style={styles.sectionSubtitle}>{lastUpdated ? `Updated ${readableTime(lastUpdated)}` : 'Queued work on your MARS host'}</Text></View>
            <Pressable accessibilityRole="button" disabled={!token || refreshing} onPress={() => void refresh()} style={styles.refreshButton}><Text style={styles.refreshButtonText}>{refreshing ? 'Loading' : 'Refresh'}</Text></Pressable>
          </View>

          <View style={styles.card}>
            <Text style={styles.fieldLabel}>New request</Text>
            <TextInput
              editable={Boolean(token) && !busy}
              multiline
              onChangeText={setObjective}
              placeholder="Describe something for MARS to handle…"
              placeholderTextColor="#81877d"
              style={[styles.input, styles.objectiveInput]}
              value={objective}
            />
            <View style={styles.attachmentActions}>
              <Pressable accessibilityRole="button" disabled={!token || busy || Boolean(attachmentTaskId) || attachments.length >= MAX_ATTACHMENTS} onPress={() => void pickImage()} style={styles.attachmentButton}><Text style={styles.attachmentButtonText}>Add image</Text></Pressable>
              <Pressable accessibilityRole="button" disabled={!token || busy || Boolean(attachmentTaskId) || attachments.length >= MAX_ATTACHMENTS} onPress={() => void pickDocument()} style={styles.attachmentButton}><Text style={styles.attachmentButtonText}>Attach file</Text></Pressable>
            </View>
            <Text style={styles.attachmentHint}>Up to 5 files, 15 MB each. Stored on your MARS host and not sent to a model automatically.</Text>
            {attachments.map((file, index) => <View key={`${file.uri}-${index}`} style={styles.attachmentRow}>
              <View style={styles.attachmentCopy}><Text numberOfLines={1} style={styles.attachmentName}>{file.name}</Text><Text style={styles.attachmentSize}>{file.size ? `${(file.size / (1024 * 1024)).toFixed(1)} MB` : 'Size checked by host'}</Text></View>
              {!attachmentTaskId ? <Pressable accessibilityRole="button" disabled={busy} onPress={() => setAttachments((current) => current.filter((_, itemIndex) => itemIndex !== index))}><Text style={styles.removeAttachmentText}>Remove</Text></Pressable> : null}
            </View>)}
            {attachmentTaskId ? <Pressable accessibilityRole="button" disabled={busy} onPress={() => void retryAttachmentUploads()} style={[styles.primaryButton, styles.submitButton, busy && styles.disabledButton]}><Text style={styles.primaryButtonText}>{busy ? 'Uploading…' : `Retry uploads to ${attachmentTaskId}`}</Text></Pressable> : null}
            <Pressable accessibilityRole="button" disabled={!objective.trim() || !token || busy || Boolean(attachmentTaskId)} onPress={() => void createTask()} style={[styles.primaryButton, styles.submitButton, (!objective.trim() || !token || busy || attachmentTaskId) && styles.disabledButton]}>
              <Text style={styles.primaryButtonText}>{busy ? 'Working…' : 'Save request'}</Text>
            </Pressable>
          </View>

          {message ? <Text accessibilityLiveRegion="polite" style={styles.message}>{message}</Text> : null}

          {tasks.length ? tasks.map((task) => <View key={task.id} style={styles.taskCard}>
            <View style={styles.taskTopline}><Text style={styles.taskStatus}>{task.status.toUpperCase()}</Text><Text style={styles.taskTime}>{readableTime(task.created_at)}</Text></View>
            <Text style={styles.taskTitle}>{task.title}</Text>
            <Text style={styles.taskDetail}>{task.detail}</Text>
            <View style={styles.taskBottomline}><Text style={styles.taskId}>{task.id} · {task.agent}</Text>{task.status === 'queued' ? <Pressable accessibilityRole="button" disabled={busy} onPress={() => void cancelTask(task)}><Text style={styles.cancelText}>Cancel</Text></Pressable> : null}</View>
          </View>) : <View style={styles.emptyCard}><Text style={styles.emptyTitle}>{connected ? 'No requests yet' : loaded ? 'Connect your MARS host' : 'Loading secure settings'}</Text><Text style={styles.emptyText}>{connected ? 'Requests saved from desktop or mobile will appear here.' : 'Add the host’s Tailscale URL and remote token above to get started.'}</Text></View>}

          <Text style={styles.footerNote}>The mobile app only saves and monitors requests. The execution service is not connected yet.</Text>
        </ScrollView>
      </KeyboardAvoidingView>
    </SafePage>
  )
}

function SafePage({ children }: { children: ReactNode }) {
  return <View style={styles.safePage}>{children}</View>
}

const styles = StyleSheet.create({
  flex: { flex: 1 },
  safePage: { flex: 1, backgroundColor: '#202721' },
  page: { width: '100%', maxWidth: 620, alignSelf: 'center', paddingHorizontal: 20, paddingTop: Platform.OS === 'android' ? 28 : 62, paddingBottom: 36 },
  header: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 33 },
  wordmark: { color: '#f0f1e9', fontSize: 17, fontWeight: '700', letterSpacing: 3 },
  kicker: { color: '#9aa495', fontSize: 8, letterSpacing: 1.8, marginTop: 4 },
  connectionBadge: { flexDirection: 'row', alignItems: 'center', gap: 7, borderWidth: 1, borderColor: '#414b41', borderRadius: 20, paddingHorizontal: 10, paddingVertical: 7, backgroundColor: '#292f29' },
  connectionOn: { borderColor: '#52604e', backgroundColor: '#2b382d' },
  connectionOff: { borderColor: '#665148', backgroundColor: '#3b302b' },
  dot: { width: 6, height: 6, borderRadius: 5, backgroundColor: '#9eaa92' },
  dotOn: { backgroundColor: '#b9cfaa' },
  dotOff: { backgroundColor: '#d4a182' },
  connectionText: { color: '#c1c6b9', fontSize: 8, fontWeight: '700', letterSpacing: 1 },
  eyebrow: { color: '#aaba9d', fontSize: 9, fontWeight: '700', letterSpacing: 2, marginBottom: 10 },
  title: { color: '#f2f0e7', fontFamily: Platform.OS === 'ios' ? 'Georgia' : 'serif', fontSize: 34, letterSpacing: -1.1 },
  subtitle: { maxWidth: 400, color: '#aeb4a9', fontSize: 12, lineHeight: 19, marginTop: 8, marginBottom: 22 },
  card: { borderWidth: 1, borderColor: '#41483f', borderRadius: 12, backgroundColor: '#292f29', padding: 16, marginBottom: 20 },
  cardHeadingRow: { flexDirection: 'row', alignItems: 'flex-start', justifyContent: 'space-between', gap: 10, marginBottom: 15 },
  cardTitle: { color: '#e9ebdf', fontSize: 13, fontWeight: '700' },
  cardSubtitle: { color: '#9ba195', fontSize: 10, marginTop: 4 },
  secureLabel: { color: '#afc19f', fontSize: 7, fontWeight: '700', letterSpacing: 1, paddingTop: 3 },
  fieldLabel: { color: '#aeb5a8', fontSize: 9, fontWeight: '600', marginBottom: 7 },
  input: { minHeight: 42, borderWidth: 1, borderColor: '#4a5148', borderRadius: 7, paddingHorizontal: 11, marginBottom: 13, backgroundColor: '#222822', color: '#f1f1e9', fontSize: 11 },
  objectiveInput: { minHeight: 72, paddingTop: 11, textAlignVertical: 'top' },
  memoryInput: { minHeight: 58, paddingTop: 10, textAlignVertical: 'top' },
  voiceLanguages: { flexDirection: 'row', flexWrap: 'wrap', gap: 7, marginBottom: 11 },
  voiceLanguage: { minHeight: 29, justifyContent: 'center', borderWidth: 1, borderColor: '#4a5148', borderRadius: 16, paddingHorizontal: 10 },
  voiceLanguageSelected: { borderColor: '#8da17e', backgroundColor: '#344033' },
  voiceLanguageText: { color: '#aab1a4', fontSize: 8 },
  voiceLanguageTextSelected: { color: '#d8e2cf', fontWeight: '700' },
  voiceInput: { minHeight: 84, paddingTop: 11, textAlignVertical: 'top' },
  voiceActions: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 9 },
  voiceMicButton: { minHeight: 38, justifyContent: 'center', borderWidth: 1, borderColor: '#65705e', borderRadius: 6, paddingHorizontal: 13 },
  voiceMicButtonText: { color: '#d5dfcb', fontSize: 9, fontWeight: '700' },
  voiceSendButton: { flex: 1 },
  voicePrivacy: { color: '#858d81', fontSize: 8, lineHeight: 13, marginTop: 11, marginBottom: 5 },
  voiceStatus: { color: '#c9d7bd', fontSize: 9, lineHeight: 14, marginTop: 8 },
  voiceBubble: { maxWidth: '96%', borderRadius: 9, padding: 11, marginTop: 9 },
  voiceBubbleUser: { alignSelf: 'flex-end', backgroundColor: '#384338' },
  voiceBubbleAssistant: { alignSelf: 'flex-start', backgroundColor: '#232923', borderWidth: 1, borderColor: '#3b423a' },
  voiceBubbleHeading: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 14, marginBottom: 5 },
  voiceBubbleRole: { color: '#aebb9f', fontSize: 7, fontWeight: '700', letterSpacing: 0.7 },
  voiceReadButton: { color: '#c6d6b7', fontSize: 8, paddingVertical: 3 },
  voiceBubbleText: { color: '#e0e4d9', fontSize: 10, lineHeight: 16 },
  voiceEmpty: { color: '#92998e', fontSize: 9, lineHeight: 14, marginTop: 12 },
  projectChoices: { gap: 7, paddingBottom: 12 },
  projectChoice: { maxWidth: 220, minHeight: 30, justifyContent: 'center', borderWidth: 1, borderColor: '#4a5148', borderRadius: 16, paddingHorizontal: 10 },
  projectChoiceSelected: { borderColor: '#8da17e', backgroundColor: '#344033' },
  projectChoiceText: { color: '#aab1a4', fontSize: 8 },
  projectChoiceTextSelected: { color: '#d8e2cf', fontWeight: '700' },
  projectMemoryInput: { minHeight: 66, paddingTop: 10, textAlignVertical: 'top' },
  projectMemoryStatus: { color: '#c9d7bd', fontSize: 9, lineHeight: 14, marginTop: 9 },
  projectMemoryRow: { borderTopWidth: 1, borderTopColor: '#3b423a', paddingVertical: 10 },
  projectMemoryEdit: { minHeight: 66, paddingTop: 9, textAlignVertical: 'top', marginBottom: 7 },
  projectMemoryActions: { flexDirection: 'row', justifyContent: 'flex-end', gap: 14 },
  projectMemoryActionText: { color: '#c6d6b7', fontSize: 8, fontWeight: '600', padding: 5 },
  projectMemoryEmpty: { alignItems: 'center', padding: 15 },
  projectFilesHeading: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 10, borderTopWidth: 1, borderTopColor: '#3b423a', paddingTop: 13, marginTop: 7, marginBottom: 7 },
  projectFilesTitle: { color: '#dce3d4', fontSize: 10, fontWeight: '700' },
  projectFilesSubtitle: { color: '#92998e', fontSize: 8, marginTop: 4 },
  projectFileUpload: { minHeight: 30, justifyContent: 'center', borderWidth: 1, borderColor: '#65705e', borderRadius: 5, paddingHorizontal: 10 },
  projectFileUploadText: { color: '#d5dfcb', fontSize: 8, fontWeight: '700' },
  projectFileRow: { flexDirection: 'row', alignItems: 'center', gap: 9, borderTopWidth: 1, borderTopColor: '#3b423a', paddingVertical: 9 },
  projectFileCopy: { flex: 1, minWidth: 0 },
  projectFileName: { color: '#d7ddcf', fontSize: 9, lineHeight: 13 },
  projectFileMeta: { color: '#858d81', fontSize: 8, marginTop: 3 },
  projectFileAction: { color: '#c6d6b7', fontSize: 8, fontWeight: '600', padding: 5 },
  approvalStatus: { color: '#c9d7bd', fontSize: 9, lineHeight: 14, marginBottom: 9 },
  localAlertsRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 12, borderWidth: 1, borderColor: '#41483f', borderRadius: 8, paddingVertical: 10, paddingHorizontal: 11, marginBottom: 12, backgroundColor: '#242a24' },
  localAlertsCopy: { flex: 1 },
  localAlertsTitle: { color: '#dce3d4', fontSize: 9, fontWeight: '700' },
  localAlertsDescription: { color: '#92998e', fontSize: 8, lineHeight: 12, marginTop: 4 },
  localAlertsButton: { minHeight: 30, justifyContent: 'center', borderWidth: 1, borderColor: '#65705e', borderRadius: 5, paddingHorizontal: 10 },
  localAlertsButtonText: { color: '#d5dfcb', fontSize: 8, fontWeight: '700' },
  approvalCard: { borderWidth: 1, borderColor: '#41483f', borderRadius: 8, backgroundColor: '#242a24', padding: 12, marginBottom: 8 },
  approvalHeading: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8 },
  approvalTitle: { flex: 1, color: '#e4e8dd', fontSize: 10, fontWeight: '700' },
  approvalBadge: { color: '#d6b08d', fontSize: 7, fontWeight: '700', letterSpacing: 0.6 },
  approvalDetail: { color: '#a6ada1', fontSize: 9, lineHeight: 14, marginTop: 7 },
  approvalMeta: { color: '#858d81', fontSize: 8, lineHeight: 13, marginTop: 8 },
  approvalActions: { flexDirection: 'row', justifyContent: 'flex-end', gap: 8, marginTop: 10 },
  approvalReject: { minHeight: 31, justifyContent: 'center', borderWidth: 1, borderColor: '#665148', borderRadius: 5, paddingHorizontal: 11 },
  approvalRejectText: { color: '#d5a187', fontSize: 8, fontWeight: '600' },
  approvalApprove: { minHeight: 31, justifyContent: 'center', borderRadius: 5, paddingHorizontal: 11, backgroundColor: '#b5c7a7' },
  approvalApproveText: { color: '#283127', fontSize: 8, fontWeight: '700' },
  attachmentActions: { flexDirection: 'row', gap: 9, marginBottom: 7 },
  attachmentButton: { minHeight: 32, justifyContent: 'center', borderWidth: 1, borderColor: '#4b5548', borderRadius: 6, paddingHorizontal: 10 },
  attachmentButtonText: { color: '#c7d0be', fontSize: 9, fontWeight: '600' },
  attachmentHint: { color: '#858d81', fontSize: 8, lineHeight: 13, marginBottom: 8 },
  memoryPrivacy: { color: '#858d81', fontSize: 8, lineHeight: 13, marginTop: 10, marginBottom: 6 },
  memoryRow: { flexDirection: 'row', alignItems: 'center', gap: 8, borderTopWidth: 1, borderTopColor: '#3b423a', paddingVertical: 10 },
  memoryText: { flex: 1, color: '#d7ddcf', fontSize: 9, lineHeight: 14 },
  memoryEmpty: { color: '#92998e', fontSize: 9, marginTop: 9 },
  attachmentRow: { flexDirection: 'row', alignItems: 'center', gap: 8, borderTopWidth: 1, borderTopColor: '#3b423a', paddingVertical: 8 },
  attachmentCopy: { flex: 1 },
  attachmentName: { color: '#d7ddcf', fontSize: 9 },
  attachmentSize: { color: '#858d81', fontSize: 8, marginTop: 3 },
  removeAttachmentText: { color: '#d5a187', fontSize: 8, padding: 5 },
  connectionActions: { flexDirection: 'row', alignItems: 'center', gap: 10, marginTop: 2 },
  primaryButton: { minHeight: 38, alignItems: 'center', justifyContent: 'center', borderRadius: 6, paddingHorizontal: 14, backgroundColor: '#b5c7a7' },
  primaryButtonText: { color: '#283127', fontSize: 10, fontWeight: '700' },
  secondaryButton: { minHeight: 38, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: '#555b51', borderRadius: 6, paddingHorizontal: 12 },
  secondaryButtonText: { color: '#d0d1c8', fontSize: 9 },
  sectionHeading: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 11 },
  sectionTitle: { color: '#edf0e5', fontSize: 17, fontWeight: '600' },
  sectionSubtitle: { color: '#9da498', fontSize: 9, marginTop: 4 },
  refreshButton: { paddingVertical: 7, paddingHorizontal: 11, borderWidth: 1, borderColor: '#4b5548', borderRadius: 6 },
  refreshButtonText: { color: '#c7d0be', fontSize: 9, fontWeight: '600' },
  submitButton: { alignSelf: 'flex-start', minWidth: 108 },
  disabledButton: { opacity: 0.45 },
  message: { color: '#c4cbbd', fontSize: 10, lineHeight: 15, marginTop: -8, marginBottom: 16 },
  taskCard: { borderWidth: 1, borderColor: '#41483f', borderRadius: 10, backgroundColor: '#292f29', padding: 14, marginBottom: 9 },
  taskTopline: { flexDirection: 'row', justifyContent: 'space-between', gap: 10 },
  taskStatus: { color: '#b7c8a9', fontSize: 8, fontWeight: '700', letterSpacing: 1 },
  taskTime: { color: '#92998e', fontSize: 8 },
  taskTitle: { color: '#eceee4', fontSize: 12, lineHeight: 17, fontWeight: '600', marginTop: 8 },
  taskDetail: { color: '#a5ab9f', fontSize: 9, lineHeight: 14, marginTop: 5 },
  taskBottomline: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginTop: 12, paddingTop: 10, borderTopWidth: 1, borderTopColor: '#3b423a' },
  taskId: { color: '#858c81', fontSize: 8 },
  cancelText: { color: '#d5a187', fontSize: 9, fontWeight: '600', paddingHorizontal: 4 },
  emptyCard: { alignItems: 'center', borderWidth: 1, borderStyle: 'dashed', borderColor: '#4b5349', borderRadius: 10, padding: 25, marginBottom: 18 },
  emptyTitle: { color: '#d8ddcf', fontSize: 12, fontWeight: '600' },
  emptyText: { maxWidth: 280, color: '#92998e', fontSize: 9, lineHeight: 15, textAlign: 'center', marginTop: 7 },
  footerNote: { color: '#7f887d', fontSize: 8, lineHeight: 14, textAlign: 'center', marginTop: 7 },
})

import { useEffect, useRef, useState, type FormEvent } from 'react'
import {
  Pulse,
  ArrowRight,
  ArrowUpRight,
  Bell,
  Brain,
  CalendarBlank,
  CaretDown,
  Check,
  CheckCircle,
  ChatCircleText,
  Clock,
  Code,
  Cpu,
  Crosshair,
  DotsThree,
  FileText,
  FilmSlate,
  FolderOpen,
  GearSix,
  Globe,
  Lightning,
  MagnifyingGlass,
  Microphone,
  PaperPlaneRight,
  Plus,
  ShieldCheck,
  ShieldWarning,
  Sparkle,
  SpeakerHigh,
  SquaresFour,
  Stop,
  Waveform,
  X,
} from '@phosphor-icons/react'
import { invoke, isTauri } from '@tauri-apps/api/core'
import { listen } from '@tauri-apps/api/event'
import {
  archiveMarsProject,
  cancelMarsTask,
  checkMarsCapabilityGaps,
  createMarsMemory,
  createMarsProject,
  createMarsProjectMemory,
  createMarsTask,
  deleteMarsMemory,
  deleteMarsProjectFile,
  deleteMarsProjectMemory,
  downloadMarsProjectFile,
  engageMarsEmergencyStop,
  generateMarsResponse,
  getMarsApprovalRequests,
  getMarsApprovals,
  getMarsAuditEvents,
  getMarsCapabilityDiscovery,
  getMarsHealth,
  getMarsIntegrations,
  getMarsLogs,
  getMarsMemories,
  getMarsMetrics,
  getMarsModelStatus,
  getMarsProjectFiles,
  getMarsProjectMemories,
  getMarsProjects,
  getMarsSystemStatus,
  getMarsTasks,
  getMarsVoiceCatalog,
  planMarsTask,
  probeMarsModelProvider,
  respondToMarsApproval,
  resumeMarsSystem,
  sendMarsSmartCommand,
  subscribeToMarsEvents,
  synthesizeMarsJarvisAudio,
  toUiTask,
  updateMarsMemory,
  updateMarsProjectMemory,
  uploadMarsProjectFile,
  type ApiApprovalRequest,
  type ApiAuditEvent,
  type ApiCapabilityCatalog,
  type ApiCapabilityCategory,
  type ApiCapabilityGapReport,
  type ApiMemory,
  type ApiMetrics,
  type ApiModelProbeResponse,
  type ApiModelStatus,
  type ApiProject,
  type ApiProjectFile,
  type ApiProjectMemory,
  type ApiRegistry,
  type ApiSkydiveGuideResponse,
  type ApiSystemControlState,
  type ApiTaskPlanDetail,
  type ApiVoiceCatalog,
  type MarsEventSubscription,
  type PlanContextOptions,
  type UiTask,
} from './api'
import { TaskInspectorDialog } from './components/TaskInspectorDialog'
import {
  ExtensionsAndMcpPanel,
  MorningBriefingCard,
  ResearchCreativeAssetsPanel,
  ToolsAndAgentsPanel,
} from './components/OperationsPanels'
import { JarvisCoreOrb, type CoreOrbState } from './components/JarvisCoreOrb'
import { SkydivePanel } from './components/SkydivePanel'
import { StudioAndToolsPanel } from './components/StudioAndToolsPanel'

type PageKey = 'overview' | 'voice' | 'skydive' | 'studio' | 'activity' | 'workspace' | 'integrations' | 'memory' | 'capabilities'
type TaskStatus = 'Running' | 'Queued' | 'Complete' | 'Cancelled'
type Task = UiTask & { progress?: number }

type MemoryEntry = Pick<ApiMemory, 'id' | 'text'> & Partial<Pick<ApiMemory, 'created_at' | 'updated_at'>>
type ConversationEntry = { id: string; text: string; source: 'voice' | 'text'; createdAt: string; role?: 'user' | 'assistant'; provider?: string; model?: string }
type VoiceTranscriptPayload = { transcript: string; is_final: boolean }

const navItems = [
  { id: 'overview' as const, label: 'HUD Core', icon: SquaresFour },
  { id: 'voice' as const, label: 'Voice', icon: Waveform },
  { id: 'skydive' as const, label: 'Skydive', icon: Crosshair },
  { id: 'studio' as const, label: 'Studio & Tools', icon: FilmSlate },
  { id: 'activity' as const, label: 'Activity', icon: Pulse },
  { id: 'workspace' as const, label: 'Workspace', icon: FolderOpen },
  { id: 'integrations' as const, label: 'Integrations', icon: GearSix },
  { id: 'memory' as const, label: 'Memory', icon: Brain },
  { id: 'capabilities' as const, label: 'Capabilities', icon: Lightning },
]

const integrationNames = ['Google Calendar', 'Gmail', 'Slack', 'GitHub', 'Framer', 'Discord']

function readMemorySyncCompleted() {
  try {
    return localStorage.getItem('mars-experience-memory-host-synced-v1') === 'true'
  } catch {
    return false
  }
}

function App() {
  const [page, setPage] = useState<PageKey>('overview')
  const [tasks, setTasks] = useState<Task[]>([])
  const [projects, setProjects] = useState<ApiProject[]>([])
  const [apiState, setApiState] = useState<'checking' | 'connected' | 'offline'>('checking')
  const [modelStatus, setModelStatus] = useState<ApiModelStatus | null>(null)
  const [systemStatus, setSystemStatus] = useState<ApiSystemControlState | null>(null)
  const [capabilityCatalog, setCapabilityCatalog] = useState<ApiCapabilityCatalog | null>(null)
  const [integrationRegistry, setIntegrationRegistry] = useState<ApiRegistry | null>(null)
  const [approvalRegistry, setApprovalRegistry] = useState<ApiRegistry | null>(null)
  const [approvalRequests, setApprovalRequests] = useState<ApiApprovalRequest[]>([])
  const [auditEvents, setAuditEvents] = useState<ApiAuditEvent[]>([])
  const [metrics, setMetrics] = useState<ApiMetrics | null>(null)
  const [voiceCatalog, setVoiceCatalog] = useState<ApiVoiceCatalog | null>(null)
  const [selectedJarvisVoice, setSelectedJarvisVoice] = useState(() => {
    try {
      return localStorage.getItem('mars-jarvis-voice-v1') || 'Daniel'
    } catch {
      return 'Daniel'
    }
  })
  const [voicePersona, setVoicePersona] = useState<'jarvis' | 'neutral'>('jarvis')
  const [jarvisRateWpm, setJarvisRateWpm] = useState(178)
  const [autoSpeakReplies, setAutoSpeakReplies] = useState(true)
  const [wakeArmed, setWakeArmed] = useState(false)
  const [wakeCapturing, setWakeCapturing] = useState(false)
  const [smartTranscript, setSmartTranscript] = useState('')
  const [smartReply, setSmartReply] = useState('')
  const [isSmartRouting, setIsSmartRouting] = useState(false)
  const [silenceDelayMs, setSilenceDelayMs] = useState(1800)
  const [motionPaused, setMotionPaused] = useState(false)
  const [externalSkydiveGuide, setExternalSkydiveGuide] = useState<ApiSkydiveGuideResponse | null>(null)
  const audioRef = useRef<HTMLAudioElement | null>(null)
  const audioUrlRef = useRef<string | null>(null)
  const webWakeRef = useRef<MarsSpeechApi | null>(null)
  const silenceTimerRef = useRef<number | null>(null)
  const wakeCapturedTextRef = useRef('')
  const wakePhaseRef = useRef<'standby' | 'capturing'>('standby')
  const smartDispatchRef = useRef<(text: string, source: 'wake_voice' | 'voice' | 'hotkey') => void>(() => undefined)
  const [activityLogMessage, setActivityLogMessage] = useState('Task and execution history is unavailable while the local API is offline.')
  const [commandText, setCommandText] = useState('')
  const [composerProjectId, setComposerProjectId] = useState('')
  const [isPlanning, setIsPlanning] = useState(false)
  const [inspectorTask, setInspectorTask] = useState<Task | null>(null)
  const [inspectorInitialPlan, setInspectorInitialPlan] = useState<ApiTaskPlanDetail | null>(null)
  const [projectMemoryRevision, setProjectMemoryRevision] = useState(0)
  const [isRefreshingCapabilities, setIsRefreshingCapabilities] = useState(false)
  const [isListening, setIsListening] = useState(false)
  const [isResponding, setIsResponding] = useState(false)
  const [isSpeaking, setIsSpeaking] = useState(false)
  const [speechLocale, setSpeechLocale] = useState(() => {
    try {
      return localStorage.getItem('mars-experience-speech-locale-v1') || navigator.language || 'en-US'
    } catch {
      return navigator.language || 'en-US'
    }
  })
  const [toast, setToast] = useState('')
  const [searchOpen, setSearchOpen] = useState(false)
  const [searchTerm, setSearchTerm] = useState('')
  const searchDialogRef = useRef<HTMLDialogElement | null>(null)
  const [memories, setMemories] = useState<MemoryEntry[]>(() => {
    try {
      const saved = localStorage.getItem('mars-experience-memory-v1')
      return saved ? (JSON.parse(saved) as MemoryEntry[]) : []
    } catch {
      return []
    }
  })
  const memoriesRef = useRef(memories)
  const memorySyncCompletedRef = useRef(readMemorySyncCompleted())
  const memorySyncInProgressRef = useRef(false)
  const [conversations, setConversations] = useState<ConversationEntry[]>(() => {
    try {
      const saved = localStorage.getItem('mars-experience-conversations-v1')
      return saved ? (JSON.parse(saved) as ConversationEntry[]) : []
    } catch {
      return []
    }
  })
  const recognitionRef = useRef<MarsSpeechApi | null>(null)
  const nativeVoiceUnlistenRef = useRef<(() => void) | null>(null)
  const nativeVoiceActiveRef = useRef(false)
  const inputSourceRef = useRef<'voice' | 'text'>('text')

  const notify = (message: string) => {
    setToast(message)
    window.setTimeout(() => setToast(''), 2800)
  }

  useEffect(() => {
    memoriesRef.current = memories
    try {
      localStorage.setItem('mars-experience-memory-v1', JSON.stringify(memories))
    } catch {
      notify('This webview could not save local preferences.')
    }
  }, [memories])

  useEffect(() => {
    try {
      localStorage.setItem('mars-experience-conversations-v1', JSON.stringify(conversations))
    } catch {
      notify('This webview could not save voice history.')
    }
  }, [conversations])

  useEffect(() => {
    try {
      localStorage.setItem('mars-experience-speech-locale-v1', speechLocale)
    } catch {
      notify('This webview could not save speech settings.')
    }
  }, [speechLocale])

  const updateTypedCommand = (value: string) => {
    inputSourceRef.current = 'text'
    setCommandText(value)
  }

  const updateVoiceTranscript = (value: string) => {
    inputSourceRef.current = 'voice'
    setCommandText(value)
  }

  const saveConversationEntry = (text: string) => {
    const entry: ConversationEntry = {
      id: crypto.randomUUID(),
      text,
      source: inputSourceRef.current,
      createdAt: new Date().toISOString(),
    }
    setConversations((current) => [entry, ...current].slice(0, 100))
    inputSourceRef.current = 'text'
  }

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        setSearchOpen((open) => !open)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])

  useEffect(() => {
    const dialog = searchDialogRef.current
    if (!dialog) return
    if (searchOpen) {
      if (!dialog.open) dialog.showModal()
    } else if (dialog.open) {
      dialog.close()
    }
  }, [searchOpen])

  useEffect(() => {
    const label = navItems.find((item) => item.id === page)?.label ?? 'Overview'
    document.title = `${label} | M.A.R.S`
  }, [page])

  useEffect(() => {
    const dialog = searchDialogRef.current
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
    const onPointerDown = (event: PointerEvent) => { pressedOutside = isOutside(event) }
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

  useEffect(() => () => {
    recognitionRef.current?.stop()
    nativeVoiceUnlistenRef.current?.()
    if (nativeVoiceActiveRef.current) void invoke('stop_voice_recognition').catch(() => undefined)
    if ('speechSynthesis' in window) window.speechSynthesis.cancel()
    if (audioRef.current) audioRef.current.pause()
    if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current)
  }, [])

  useEffect(() => {
    try { localStorage.setItem('mars-jarvis-voice-v1', selectedJarvisVoice) } catch { /* ignore */ }
  }, [selectedJarvisVoice])

  const executeSmartPrompt = async (prompt: string, source: 'wake_voice' | 'voice' | 'hotkey' = 'wake_voice') => {
    const clean = prompt.trim()
    if (!clean || isSmartRouting) return
    if (apiState !== 'connected') {
      notify('Connect the local API to run hands-free smart commands.')
      return
    }
    setWakeCapturing(false)
    setSmartTranscript(clean)
    setIsSmartRouting(true)
    setIsResponding(true)
    try {
      const result = await sendMarsSmartCommand(clean, source, voicePersona)
      setSmartReply(result.spoken_reply)
      const nowIso = new Date().toISOString()
      const assistantEntry: ConversationEntry = {
        id: crypto.randomUUID(),
        text: result.spoken_reply,
        source: 'text',
        role: 'assistant',
        provider: result.mode,
        model: result.risk_level,
        createdAt: nowIso,
      }
      const userEntry: ConversationEntry = {
        id: crypto.randomUUID(),
        text: clean,
        source: 'voice',
        role: 'user',
        createdAt: nowIso,
      }
      setConversations((current) => [assistantEntry, userEntry, ...current].slice(0, 100))
      if (result.mode === 'skydive_guide' && result.payload && 'capture_id' in result.payload) {
        setExternalSkydiveGuide(result.payload as unknown as ApiSkydiveGuideResponse)
        setPage('skydive')
      }
      if (result.mode === 'approval_needed') {
        void getMarsApprovalRequests().then(setApprovalRequests).catch(() => undefined)
        setPage('activity')
      }
      if (result.task_id) {
        void getMarsTasks().then((rows) => setTasks(rows.map(toUiTask))).catch(() => undefined)
      }
      void getMarsAuditEvents(50).then(setAuditEvents).catch(() => undefined)
      void getMarsMetrics().then(setMetrics).catch(() => undefined)
      if (autoSpeakReplies) void speakResponse(result.spoken_reply)
      notify(`${result.mode.replaceAll('_', ' ')}: ${result.detail}`)
    } catch (error) {
      notify(error instanceof Error ? error.message : 'Smart command failed.')
    } finally {
      setIsSmartRouting(false)
      setIsResponding(false)
    }
  }
  smartDispatchRef.current = (text, source) => { void executeSmartPrompt(text, source) }

  // Native Tauri global wake-word ("MARS"), silence auto-execution & hotkey listeners.
  useEffect(() => {
    if (!isTauri()) return
    const cleanups: Array<() => void> = []
    void (async () => {
      try {
        cleanups.push(await listen('mars-wake-detected', () => {
          stopSpeaking()
          setWakeCapturing(true)
          setSmartReply('')
        }))
        cleanups.push(await listen<{ transcript: string }>('mars-smart-transcript', (event) => {
          setSmartTranscript(event.payload.transcript)
        }))
        cleanups.push(await listen<{ prompt: string }>('mars-smart-prompt-ready', (event) => {
          const prompt = (event.payload.prompt || '').trim()
          if (prompt) smartDispatchRef.current(prompt, 'wake_voice')
        }))
        cleanups.push(await listen<{ armed: boolean; capturing: boolean }>('mars-wake-status', (event) => {
          setWakeArmed(event.payload.armed)
          setWakeCapturing(event.payload.capturing)
        }))
        cleanups.push(await listen('mars-open-skydive', () => {
          setPage('skydive')
        }))
      } catch {
        // Ignore when event permissions are unavailable.
      }
    })()
    return () => {
      cleanups.forEach((fn) => fn())
    }
  }, [])

  // Web Speech fallback wake-word listener when running in browser preview.
  const toggleWakeListener = async () => {
    const isMacTauri = isTauri() && /Macintosh|Mac OS X|MacIntel/i.test(navigator.userAgent + navigator.platform)
    if (isMacTauri) {
      try {
        if (wakeArmed) {
          await invoke('stop_wake_listener')
          setWakeArmed(false)
          setWakeCapturing(false)
          notify('Background wake listener paused.')
        } else {
          await invoke('start_wake_listener', { locale: speechLocale, silenceMs: silenceDelayMs })
          setWakeArmed(true)
          notify('Always-on wake listener armed. Say "Mars" followed by your command.')
        }
      } catch (error) {
        notify('Wake listener could not start: ' + (error instanceof Error ? error.message : String(error)))
      }
      return
    }

    if (wakeArmed) {
      if (silenceTimerRef.current !== null) window.clearTimeout(silenceTimerRef.current)
      webWakeRef.current?.stop()
      webWakeRef.current = null
      wakePhaseRef.current = 'standby'
      setWakeArmed(false)
      setWakeCapturing(false)
      notify('Browser wake listener paused.')
      return
    }

    const SpeechApi = (window as MarsWindow).SpeechRecognition ?? (window as MarsWindow).webkitSpeechRecognition
    if (!SpeechApi) {
      notify('Speech recognition is unavailable in this browser. Use the dedicated M.A.R.S Mac app for always-on wake word.')
      return
    }
    const recognition = new SpeechApi()
    recognition.lang = speechLocale
    recognition.interimResults = true
    ;(recognition as unknown as { continuous: boolean }).continuous = true
    recognition.onresult = (event) => {
      const results = event.results
      const latest = results[results.length - 1]?.[0]?.transcript || ''
      const match = /\b(?:hey\s+|ok(?:ay)?\s+)?(?:mars|m\.a\.r\.s\.?)\b[,:\s]*(.*)$/i.exec(latest)
      if (wakePhaseRef.current === 'standby' && match) {
        wakePhaseRef.current = 'capturing'
        setWakeCapturing(true)
        stopSpeaking()
        const tail = (match[1] || '').trim()
        wakeCapturedTextRef.current = tail
        setSmartTranscript(tail)
      } else if (wakePhaseRef.current === 'capturing') {
        const cleaned = match ? (match[1] || '').trim() : latest.trim()
        if (cleaned) {
          wakeCapturedTextRef.current = cleaned
          setSmartTranscript(cleaned)
        }
      }
      if (wakePhaseRef.current === 'capturing' && wakeCapturedTextRef.current.trim()) {
        if (silenceTimerRef.current !== null) window.clearTimeout(silenceTimerRef.current)
        silenceTimerRef.current = window.setTimeout(() => {
          const finalPrompt = wakeCapturedTextRef.current.trim()
          wakeCapturedTextRef.current = ''
          wakePhaseRef.current = 'standby'
          setWakeCapturing(false)
          if (finalPrompt) smartDispatchRef.current(finalPrompt, 'wake_voice')
        }, silenceDelayMs)
      }
    }
    recognition.onend = () => {
      if (webWakeRef.current === recognition) {
        try { recognition.start() } catch { setWakeArmed(false) }
      }
    }
    webWakeRef.current = recognition
    try {
      recognition.start()
      setWakeArmed(true)
      notify('Wake listener armed. Say "Mars" followed by your request—it executes automatically when you pause.')
    } catch {
      notify('Could not start microphone wake listener.')
    }
  }

  useEffect(() => {
    let active = true
    let socket: MarsEventSubscription | null = null
    let eventsStarted = false

    const refreshAll = async () => {
      try {
        await getMarsHealth()
        const [
          remoteTasks,
          remoteProjects,
          remoteModelStatus,
          remoteSystemStatus,
          remoteCapabilityCatalog,
          remoteIntegrations,
          remoteApprovals,
          remoteApprovalRequests,
          recentLogs,
          remoteAuditEvents,
          remoteMetrics,
          remoteVoiceCatalog,
          remoteMemories,
        ] = await Promise.all([
          getMarsTasks(),
          getMarsProjects().catch(() => null),
          getMarsModelStatus().catch(() => null),
          getMarsSystemStatus().catch(() => null),
          getMarsCapabilityDiscovery(false).catch(() => null),
          getMarsIntegrations().catch(() => null),
          getMarsApprovals().catch(() => null),
          getMarsApprovalRequests().catch(() => []),
          getMarsLogs(50).catch(() => null),
          getMarsAuditEvents(50).catch(() => []),
          getMarsMetrics().catch(() => null),
          getMarsVoiceCatalog().catch(() => null),
          getMarsMemories().catch(() => null),
        ])
        if (!active) return
        let syncedMemories: ApiMemory[] | null = memorySyncInProgressRef.current ? null : remoteMemories
        if (remoteMemories && !memorySyncCompletedRef.current && !memorySyncInProgressRef.current) {
          memorySyncInProgressRef.current = true
          try {
            const hostMemoryIds = new Set(remoteMemories.map((entry) => entry.id))
            const localMemoriesNotYetOnHost = memoriesRef.current.filter((entry) => !hostMemoryIds.has(entry.id))
            if (localMemoriesNotYetOnHost.length > 0) {
              const imported = await Promise.all(
                localMemoriesNotYetOnHost.map((entry) => createMarsMemory(entry.text, entry.id)),
              )
              syncedMemories = [...remoteMemories, ...imported].sort(
                (a, b) => b.updated_at.localeCompare(a.updated_at),
              )
            }
            memorySyncCompletedRef.current = true
            try { localStorage.setItem('mars-experience-memory-host-synced-v1', 'true') } catch { /* Keep host data in state if storage is unavailable. */ }
          } catch {
            syncedMemories = null
            notify('Existing preferences could not be copied to the MARS host yet.')
          } finally {
            memorySyncInProgressRef.current = false
          }
        }
        setApiState('connected')
        setTasks(remoteTasks.map(toUiTask))
        setProjects(remoteProjects ?? [])
        setModelStatus(remoteModelStatus)
        setSystemStatus(remoteSystemStatus)
        setCapabilityCatalog(remoteCapabilityCatalog)
        setIntegrationRegistry(remoteIntegrations)
        setApprovalRegistry(remoteApprovals)
        setApprovalRequests(remoteApprovalRequests)
        setAuditEvents(remoteAuditEvents)
        setMetrics(remoteMetrics)
        if (remoteVoiceCatalog) {
          setVoiceCatalog(remoteVoiceCatalog)
          if (
            remoteVoiceCatalog.recommended_voice &&
            !remoteVoiceCatalog.voices.some((v) => v.name === selectedJarvisVoice)
          ) {
            setSelectedJarvisVoice(remoteVoiceCatalog.recommended_voice)
          }
        }
        setActivityLogMessage(recentLogs?.message ?? 'Saved task history is available; tool execution logs are not connected.')
        if (syncedMemories) {
          memoriesRef.current = syncedMemories
          setMemories(syncedMemories)
        }
        if (!eventsStarted) {
          socket = subscribeToMarsEvents(
            () => { void refreshAll() },
            () => { setProjectMemoryRevision((value) => value + 1) },
            () => { void refreshAll() },
            () => { void refreshAll() },
          )
          eventsStarted = true
        }
      } catch {
        if (active) {
          setApiState('offline')
          setProjects([])
          setModelStatus(null)
          setSystemStatus(null)
          setCapabilityCatalog(null)
          setIntegrationRegistry(null)
          setApprovalRegistry(null)
          setApprovalRequests([])
          setAuditEvents([])
          setActivityLogMessage('Task and execution history is unavailable while the local API is offline.')
        }
      }
    }

    void refreshAll()
    const retryTimer = window.setInterval(() => { void refreshAll() }, 12000)
    return () => {
      active = false
      window.clearInterval(retryTimer)
      socket?.close()
    }
  }, [])

  const submitCommand = async (
    event: FormEvent<HTMLFormElement>,
    mode: 'save' | 'plan',
    contextOptions: PlanContextOptions,
  ) => {
    event.preventDefault()
    const title = commandText.trim()
    if (!title || isPlanning) return
    if (apiState === 'connected') {
      if (mode === 'plan') {
        setIsPlanning(true)
        try {
          const detail = await planMarsTask(title, contextOptions)
          const uiTask = toUiTask(detail.task)
          setTasks((current) => [uiTask, ...current.filter((item) => item.id !== uiTask.id)])
          if (detail.approvals_created.length > 0) {
            setApprovalRequests((current) => [...detail.approvals_created, ...current])
          }
          saveConversationEntry(title)
          setCommandText('')
          setInspectorInitialPlan(detail)
          setInspectorTask(uiTask)
          setPage('activity')
          notify(`Planned ${detail.nodes.length} steps (${detail.plan.overall_risk_level}). Execution services are not connected yet.`)
          void getMarsAuditEvents(50).then(setAuditEvents).catch(() => undefined)
          void getMarsSystemStatus().then(setSystemStatus).catch(() => undefined)
          void getMarsModelStatus().then(setModelStatus).catch(() => undefined)
        } catch (error) {
          notify(error instanceof Error ? error.message : 'The Supervisor could not generate a plan.')
        } finally {
          setIsPlanning(false)
        }
        return
      }
      try {
        const savedTask = await createMarsTask(title, contextOptions.project_id)
        setTasks((current) => [toUiTask(savedTask), ...current])
        saveConversationEntry(title)
        setCommandText('')
        notify('Request saved locally. Execution services are not connected yet.')
        void getMarsAuditEvents(50).then(setAuditEvents).catch(() => undefined)
      } catch {
        setApiState('offline')
        notify('The local API could not save this request. It has not been queued.')
        return
      }
    } else {
      saveConversationEntry(title)
      const nextTask: Task = {
        id: 'PREVIEW-' + String(Date.now()).slice(-4),
        title,
        detail: 'Added to the local preview queue. No execution service is connected.',
        status: 'Queued',
        agent: 'Not assigned',
        time: 'Just now',
        created_at: new Date().toISOString(),
        plan_status: 'unplanned',
      }
      setTasks((current) => [nextTask, ...current])
      setCommandText('')
      notify('Request added to the local preview queue.')
    }
    setPage('activity')
  }

  const refreshCapabilityScan = async () => {
    if (apiState !== 'connected' || isRefreshingCapabilities) return
    setIsRefreshingCapabilities(true)
    try {
      const catalog = await getMarsCapabilityDiscovery(true)
      setCapabilityCatalog(catalog)
      notify(`Host capability scan updated (${catalog.summary.installed ?? 0} installed locally).`)
    } catch {
      notify('Could not refresh host capability discovery.')
    } finally {
      setIsRefreshingCapabilities(false)
    }
  }

  const toggleEmergencyStop = async (stop: boolean, reason = '') => {
    if (apiState !== 'connected') return
    try {
      const updated = stop
        ? await engageMarsEmergencyStop(reason || 'Paused by user from Control Room.')
        : await resumeMarsSystem()
      setSystemStatus(updated)
      void getMarsAuditEvents(50).then(setAuditEvents).catch(() => undefined)
      void getMarsCapabilityDiscovery(false).then(setCapabilityCatalog).catch(() => undefined)
      notify(stop ? 'Emergency stop engaged. Planning and model requests are paused.' : 'M.A.R.S resumed.')
    } catch {
      notify('Could not update emergency stop state.')
    }
  }

  const handlePlanCreated = (detail: ApiTaskPlanDetail) => {
    const uiTask = toUiTask(detail.task)
    setTasks((current) => current.map((item) => item.id === uiTask.id ? uiTask : item))
    if (detail.approvals_created.length > 0) {
      setApprovalRequests((current) => [...detail.approvals_created, ...current])
    }
    setInspectorTask(uiTask)
    setInspectorInitialPlan(detail)
    void getMarsAuditEvents(50).then(setAuditEvents).catch(() => undefined)
    void getMarsSystemStatus().then(setSystemStatus).catch(() => undefined)
    void getMarsModelStatus().then(setModelStatus).catch(() => undefined)
  }

  const askMars = async () => {
    const message = commandText.trim()
    if (!message || isResponding) return
    if (apiState !== 'connected') {
      notify('Connect the local API to send a conversation to M.A.R.S.')
      return
    }
    setIsResponding(true)
    try {
      const response = await generateMarsResponse(
        message,
        conversations.slice(0, 8).reverse().map((entry) => ({
          role: entry.role === 'assistant' ? 'assistant' as const : 'user' as const,
          text: entry.text,
        })),
        voicePersona,
      )
      const createdAt = new Date().toISOString()
      const userEntry: ConversationEntry = {
        id: crypto.randomUUID(), text: message, source: inputSourceRef.current, role: 'user', createdAt,
      }
      const assistantEntry: ConversationEntry = {
        id: crypto.randomUUID(), text: response.text, source: 'text', role: 'assistant',
        provider: response.provider, model: response.model, createdAt: response.created_at,
      }
      setConversations((current) => [assistantEntry, userEntry, ...current].slice(0, 100))
      setCommandText('')
      inputSourceRef.current = 'text'
      if (autoSpeakReplies) void speakResponse(response.text)
    } catch {
      notify('M.A.R.S could not answer. Check the API connection and model provider status.')
    } finally {
      setIsResponding(false)
    }
  }

  const createProject = async (name: string, description: string): Promise<boolean> => {
    if (apiState !== 'connected') {
      notify('Connect the local API to save a project.')
      return false
    }
    try {
      const project = await createMarsProject(name, description)
      setProjects((current) => [project, ...current.filter((item) => item.id !== project.id)])
      notify('Project saved locally.')
      return true
    } catch {
      notify('The project could not be saved. Check the local API and try again.')
      return false
    }
  }

  const archiveProject = async (projectId: string) => {
    try {
      const project = await archiveMarsProject(projectId)
      setProjects((current) => current.map((item) => item.id === project.id ? project : item))
      notify('Project archived. Its details remain available in the workspace.')
    } catch {
      notify('The project could not be archived. Refresh the workspace and try again.')
    }
  }

  const stopSpeaking = () => {
    if ('speechSynthesis' in window) window.speechSynthesis.cancel()
    if (audioRef.current) {
      audioRef.current.pause()
      audioRef.current.currentTime = 0
    }
    if (audioUrlRef.current) {
      URL.revokeObjectURL(audioUrlRef.current)
      audioUrlRef.current = null
    }
    setIsSpeaking(false)
  }

  const speakResponse = async (text: string) => {
    stopSpeaking()
    // Prefer native macOS British JARVIS voice (Daniel) via local API when available.
    if (apiState === 'connected' && voiceCatalog?.available) {
      try {
        setIsSpeaking(true)
        const wavBlob = await synthesizeMarsJarvisAudio(text, selectedJarvisVoice, jarvisRateWpm)
        const objectUrl = URL.createObjectURL(wavBlob)
        audioUrlRef.current = objectUrl
        const audio = new Audio(objectUrl)
        audioRef.current = audio
        audio.onended = () => {
          setIsSpeaking(false)
          if (audioUrlRef.current === objectUrl) {
            URL.revokeObjectURL(objectUrl)
            audioUrlRef.current = null
          }
        }
        audio.onerror = () => setIsSpeaking(false)
        await audio.play()
        return
      } catch {
        setIsSpeaking(false)
      }
    }
    if (!('speechSynthesis' in window)) {
      notify('Read-aloud is not available in this webview.')
      return
    }
    const utterance = new SpeechSynthesisUtterance(text)
    const availableVoices = window.speechSynthesis.getVoices()
    const britishVoice =
      availableVoices.find((v) => v.name.toLowerCase().includes('daniel')) ??
      availableVoices.find((v) => v.lang.toLowerCase() === 'en-gb')
    if (britishVoice) utterance.voice = britishVoice
    utterance.lang = britishVoice?.lang || (voicePersona === 'jarvis' ? 'en-GB' : speechLocale)
    utterance.rate = voicePersona === 'jarvis' ? 0.94 : 1.0
    utterance.pitch = voicePersona === 'jarvis' ? 0.92 : 1.0
    utterance.onstart = () => setIsSpeaking(true)
    utterance.onend = () => setIsSpeaking(false)
    utterance.onerror = () => setIsSpeaking(false)
    window.speechSynthesis.speak(utterance)
  }

  const cancelQueuedTask = async (task: Task) => {
    try {
      const cancelled = await cancelMarsTask(task.id)
      setTasks((current) => current.map((item) => item.id === task.id ? toUiTask(cancelled) : item))
      notify('Queued task cancelled.')
    } catch {
      notify('This task could not be cancelled. Refresh the task history and try again.')
    }
  }

  const resolveApproval = async (approvalId: string, decision: 'approve' | 'reject') => {
    try {
      const updated = await respondToMarsApproval(approvalId, decision)
      setApprovalRequests((current) => current.map((entry) => entry.id === updated.id ? updated : entry))
      notify(decision === 'approve'
        ? 'Approval recorded. No action runs automatically in this phase.'
        : 'Approval rejected and recorded.')
      return true
    } catch {
      notify('The approval could not be updated. Refresh the inbox and try again.')
      return false
    }
  }

  const toggleListening = async () => {
    if (!isListening && isSpeaking) stopSpeaking()
    if (isListening) {
      if (nativeVoiceActiveRef.current) {
        try {
          const finalTranscript = await invoke<string>('stop_voice_recognition')
          if (finalTranscript.trim()) updateVoiceTranscript(finalTranscript)
        } catch {
          notify('Native voice input could not stop cleanly.')
        }
        nativeVoiceActiveRef.current = false
        nativeVoiceUnlistenRef.current?.()
        nativeVoiceUnlistenRef.current = null
      } else {
        recognitionRef.current?.stop()
      }
      setIsListening(false)
      return
    }

    const isMacTauri = isTauri() && /Macintosh|Mac OS X|MacIntel/i.test(navigator.userAgent + navigator.platform)
    if (isMacTauri) {
      let unlisten: (() => void) | undefined
      try {
        unlisten = await listen<VoiceTranscriptPayload>('mars-voice-transcript', (event) => {
          updateVoiceTranscript(event.payload.transcript)
        })
        await invoke('start_voice_recognition', { locale: speechLocale })
        nativeVoiceUnlistenRef.current = unlisten
        nativeVoiceActiveRef.current = true
        setIsListening(true)
      } catch (error) {
        unlisten?.()
        const detail = error instanceof Error ? error.message : String(error)
        notify('Voice input could not start: ' + detail)
      }
      return
    }

    const speechWindow = window as MarsWindow
    const SpeechApi = speechWindow.SpeechRecognition ?? speechWindow.webkitSpeechRecognition
    if (!SpeechApi) {
      notify('Speech recognition is not available in this webview yet. You can still type a request.')
      return
    }
    const recognition = new SpeechApi()
    recognition.lang = speechLocale
    recognition.interimResults = true
    recognition.onresult = (event) => {
      const spoken = event.results[event.results.length - 1]?.[0]?.transcript
      if (spoken) updateVoiceTranscript(spoken)
    }
    recognition.onerror = () => {
      setIsListening(false)
      notify('Microphone input could not start. Check microphone permission and try again.')
    }
    recognition.onend = () => setIsListening(false)
    recognitionRef.current = recognition
    try {
      recognition.start()
      setIsListening(true)
    } catch {
      setIsListening(false)
      notify('The microphone is already active or unavailable.')
    }
  }

  const saveMemory = async (text: string): Promise<boolean> => {
    const cleanText = text.trim()
    if (!cleanText) return false
    if (apiState !== 'connected') {
      notify('Connect the local API to save a shared preference.')
      return false
    }
    try {
      const entry = await createMarsMemory(cleanText)
      const next = [entry, ...memoriesRef.current.filter((item) => item.id !== entry.id)]
      memoriesRef.current = next
      setMemories(next)
      notify('Preference saved to your MARS host and shared with mobile.')
      return true
    } catch {
      notify('Preference could not be saved. Check the local API and try again.')
      return false
    }
  }

  const updateMemory = async (id: string, text: string): Promise<boolean> => {
    if (apiState !== 'connected') return false
    try {
      const updated = await updateMarsMemory(id, text)
      const next = [updated, ...memoriesRef.current.filter((entry) => entry.id !== id)]
      memoriesRef.current = next
      setMemories(next)
      notify('Preference updated on your MARS host.')
      return true
    } catch {
      notify('Preference could not be updated. Check the local API and try again.')
      return false
    }
  }

  const removeMemory = async (id: string) => {
    if (apiState !== 'connected') {
      notify('Connect the local API to remove a shared preference.')
      return
    }
    try {
      await deleteMarsMemory(id)
      const next = memoriesRef.current.filter((entry) => entry.id !== id)
      memoriesRef.current = next
      setMemories(next)
      notify('Preference removed from your MARS host and mobile.')
    } catch {
      notify('Preference could not be removed. Check the local API and try again.')
    }
  }

  const pageTitle = navItems.find((item) => item.id === page)?.label ?? 'Overview'
  const filteredNav = navItems.filter((item) => item.label.toLowerCase().includes(searchTerm.toLowerCase()))

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand-lockup">
          <div className="brand-mark" aria-hidden="true"><span /><span /><i /></div>
          <div className="brand-copy">
            <strong>M.A.R.S</strong>
            <span>PERSONAL INTELLIGENCE</span>
          </div>
        </div>

        <div className="sidebar-section-label">CONTROL ROOM</div>
        <nav className="main-nav" aria-label="Main navigation">
          {navItems.map((item) => {
            const Icon = item.icon
            return (
              <button
                className={'nav-item' + (page === item.id ? ' active' : '')}
                key={item.id}
                onClick={() => setPage(item.id)}
                aria-current={page === item.id ? 'page' : undefined}
              >
                <Icon size={18} weight={page === item.id ? 'fill' : 'regular'} />
                <span>{item.label}</span>
                {item.id === 'activity' && tasks.some((task) => task.status === 'Running') && <span className="nav-count">1</span>}
              </button>
            )
          })}
        </nav>

        <div className="sidebar-spacer" />
        <div className="host-card">
          <div className="host-icon"><Cpu size={17} weight="regular" /></div>
          <div className="host-copy">
            <strong>MacBook Air M4</strong>
            <span><i className="online-dot" /> {apiState === 'connected' ? 'Local API connected' : 'Local preview'}</span>
          </div>
          <DotsThree size={20} weight="bold" className="host-more" />
        </div>
        <div className="sidebar-controls-row">
          <div className="sidebar-footnote">M.A.R.S · HUD 2.0</div>
          <button type="button" className="fx-toggle" onClick={() => setMotionPaused((p) => !p)}>
            {motionPaused ? 'Play FX' : 'Pause FX'}
          </button>
        </div>
      </aside>

      <main className="main-area">
        <header className="topbar">
          <div className="breadcrumb"><span>STARK HUD</span><span className="crumb-slash">/</span><strong>{pageTitle}</strong></div>
          <div className="topbar-actions">
            <button
              type="button"
              className={'wake-toggle-btn' + (wakeCapturing ? ' capturing' : wakeArmed ? ' armed' : '')}
              onClick={() => void toggleWakeListener()}
              aria-pressed={wakeArmed}
            >
              <span className="wake-dot" />
              {wakeCapturing ? 'LISTENING…' : wakeArmed ? 'WAKE: "MARS" ARMED' : 'ARM WAKE "MARS"'}
            </button>
            <span className={'preview-status' + (apiState === 'connected' ? ' connected' : '')}><i className="status-dot" /> {apiState === 'connected' ? 'API ONLINE' : apiState === 'checking' ? 'LINKING' : 'OFFLINE'}</span>
            <button className="icon-button search-trigger" aria-label="Search pages" onClick={() => setSearchOpen(true)}>
              <MagnifyingGlass size={18} />
              <span>Search</span>
              <kbd>⌘ K</kbd>
            </button>
            <button className="icon-button notification-button" aria-label="Open activity" onClick={() => setPage('activity')}>
              <Bell size={18} />
            </button>
            <button className="profile-button" onClick={() => notify('Personal profile settings will be available with the Memory service.')} aria-label="Profile settings">
              <span className="profile-monogram">M</span>
              <CaretDown size={13} />
            </button>
          </div>
        </header>

        <div className="page-scroll">
          {(wakeCapturing || isSmartRouting || smartReply) && (
            <div className="smart-voice-banner" role="status" aria-live="polite">
              <Waveform size={20} />
              <div>
                <strong>{isSmartRouting ? 'M.A.R.S executing smart command…' : wakeCapturing ? 'Capturing prompt — pauses auto-execute' : 'Last smart response'}</strong>
                <p>{wakeCapturing || isSmartRouting ? (smartTranscript || 'Listening for your request…') : smartReply}</p>
              </div>
              {smartReply && !wakeCapturing && !isSmartRouting && (
                <button type="button" className="archive-project-button" onClick={() => setSmartReply('')}>Dismiss</button>
              )}
            </div>
          )}
          {systemStatus?.emergency_stop && (
            <div className="emergency-banner" role="alert">
              <ShieldWarning size={18} />
              <div>
                <strong>Emergency stop active</strong>
                <span>{systemStatus.reason || 'Planning and model requests are paused.'}</span>
              </div>
              <button type="button" onClick={() => void toggleEmergencyStop(false)}>Resume M.A.R.S</button>
            </div>
          )}
          {page === 'overview' && (
            <OverviewScreen
              tasks={tasks}
              projects={projects}
              commandText={commandText}
              setCommandText={updateTypedCommand}
              selectedProjectId={composerProjectId}
              setSelectedProjectId={setComposerProjectId}
              isListening={isListening}
              isPlanning={isPlanning}
              toggleListening={toggleListening}
              submitCommand={submitCommand}
              onNavigate={setPage}
              apiState={apiState}
              modelStatus={modelStatus}
              systemStatus={systemStatus}
              capabilityCatalog={capabilityCatalog}
              metrics={metrics}
              orbState={
                systemStatus?.emergency_stop
                  ? 'stopped'
                  : isSpeaking
                    ? 'speaking'
                    : isPlanning || isResponding || isSmartRouting
                      ? 'thinking'
                      : isListening || wakeCapturing
                        ? 'listening'
                        : wakeArmed
                          ? 'armed'
                          : 'idle'
              }
              motionPaused={motionPaused}
              onSpeakText={(text) => void speakResponse(text)}
              onToast={notify}
              pendingApprovalCount={approvalRequests.filter((item) => item.status === 'pending').length}
            />
          )}
          {page === 'skydive' && (
            <SkydivePanel
              apiState={apiState}
              emergencyStopped={Boolean(systemStatus?.emergency_stop)}
              externalGuide={externalSkydiveGuide}
              onSpeak={(text) => void speakResponse(text)}
              onToast={notify}
              onEmergencyStop={() => void toggleEmergencyStop(true, 'Halted from Skydive HUD.')}
            />
          )}
          {page === 'studio' && (
            <StudioAndToolsPanel
              apiState={apiState}
              emergencyStopped={Boolean(systemStatus?.emergency_stop)}
              onToast={notify}
              onSpeak={(text) => void speakResponse(text)}
            />
          )}
          {page === 'voice' && <VoiceScreen
            entries={conversations}
            commandText={commandText}
            isListening={isListening}
            isResponding={isResponding}
            isSpeaking={isSpeaking}
            locale={speechLocale}
            voiceCatalog={voiceCatalog}
            selectedVoice={selectedJarvisVoice}
            voicePersona={voicePersona}
            rateWpm={jarvisRateWpm}
            autoSpeak={autoSpeakReplies}
            silenceDelayMs={silenceDelayMs}
            wakeArmed={wakeArmed}
            wakeCapturing={wakeCapturing}
            motionPaused={motionPaused}
            draftSource={inputSourceRef.current}
            onLocaleChange={setSpeechLocale}
            onVoiceChange={setSelectedJarvisVoice}
            onPersonaChange={setVoicePersona}
            onRateChange={setJarvisRateWpm}
            onAutoSpeakChange={setAutoSpeakReplies}
            onSilenceDelayChange={setSilenceDelayMs}
            onToggleWake={() => void toggleWakeListener()}
            onCommandChange={updateTypedCommand}
            onToggleListening={toggleListening}
            onAskMars={askMars}
            onSpeak={(text) => void speakResponse(text)}
            onStopSpeaking={stopSpeaking}
            onUseRequest={(text, source) => { inputSourceRef.current = source; setCommandText(text); setPage('overview') }}
            onClearHistory={() => setConversations([])}
            onRemoveEntry={(id) => setConversations((current) => current.filter((entry) => entry.id !== id))}
          />}
          {page === 'activity' && <ActivityScreen
            tasks={tasks}
            onToast={notify}
            onCancelTask={cancelQueuedTask}
            onInspectTask={(task) => { setInspectorInitialPlan(null); setInspectorTask(task) }}
            onResolveApproval={resolveApproval}
            apiState={apiState}
            logMessage={activityLogMessage}
            approvals={approvalRegistry}
            approvalRequests={approvalRequests}
            auditEvents={auditEvents}
          />}
          {page === 'workspace' && <WorkspaceScreen
            projects={projects}
            tasks={tasks}
            apiState={apiState}
            onCreateProject={createProject}
            onArchiveProject={archiveProject}
            onStartProjectTask={(projectId) => { setComposerProjectId(projectId); setPage('overview') }}
            onToast={notify}
          />}
          {page === 'integrations' && <IntegrationsScreen
            onToast={notify}
            modelStatus={modelStatus}
            systemStatus={systemStatus}
            apiState={apiState}
            registry={integrationRegistry}
            onToggleEmergencyStop={toggleEmergencyStop}
            onRefreshAudit={() => {
              void getMarsAuditEvents(50).then(setAuditEvents).catch(() => undefined)
              void getMarsModelStatus().then(setModelStatus).catch(() => undefined)
              void getMarsApprovalRequests().then(setApprovalRequests).catch(() => undefined)
            }}
          />}
          {page === 'memory' && <MemoryScreen
            memories={memories}
            projects={projects}
            apiState={apiState}
            projectMemoryRevision={projectMemoryRevision}
            onSave={saveMemory}
            onUpdate={updateMemory}
            onRemove={removeMemory}
          />}
          {page === 'capabilities' && <CapabilitiesScreen
            onToast={notify}
            catalog={capabilityCatalog}
            apiState={apiState}
            isRefreshing={isRefreshingCapabilities}
            onRefresh={() => void refreshCapabilityScan()}
            onOpenIntegrations={() => setPage('integrations')}
          />}
          <footer className="page-footer"><span>{apiState === 'connected' ? 'Local API connected · task execution services are not connected' : 'Local preview data · no services connected'}</span><span>M.A.R.S Experience Plane</span></footer>
        </div>
      </main>

      <TaskInspectorDialog
        task={inspectorTask}
        projects={projects}
        apiState={apiState}
        modelConfigured={Boolean(modelStatus?.configured)}
        emergencyStopped={Boolean(systemStatus?.emergency_stop)}
        initialPlan={inspectorInitialPlan}
        onClose={() => { setInspectorTask(null); setInspectorInitialPlan(null) }}
        onPlanned={handlePlanCreated}
        onCancelTask={cancelQueuedTask}
        onToast={notify}
      />

      <dialog
        ref={searchDialogRef}
        className="command-dialog"
        aria-label="Navigate M.A.R.S"
        onClose={() => {
          if (searchDialogRef.current) searchDialogRef.current.returnValue = ''
          setSearchOpen(false)
          setSearchTerm('')
        }}
        {...({ closedby: 'any' } as Record<string, string>)}
      >
        <div className="command-menu">
          <div className="command-search-row">
            <MagnifyingGlass size={19} />
            <input autoFocus value={searchTerm} onChange={(event) => setSearchTerm(event.target.value)} placeholder="Go to a page…" aria-label="Search pages" />
            <button type="button" className="escape-key" onClick={() => setSearchOpen(false)}>ESC</button>
          </div>
          <div className="command-menu-label">PAGES</div>
          {filteredNav.length ? filteredNav.map((item) => {
            const Icon = item.icon
            return <button type="button" className="command-menu-item" key={item.id} onClick={() => { setPage(item.id); setSearchOpen(false); setSearchTerm('') }}><Icon size={18} /><span>{item.label}</span><ArrowRight size={15} /></button>
          }) : <div className="no-search-results">No matching pages.</div>}
        </div>
      </dialog>
      {toast && <div className="toast" role="status" aria-live="polite"><CheckCircle size={18} weight="fill" />{toast}</div>}
    </div>
  )
}

function PageHeading({ eyebrow, title, description, action }: { eyebrow: string; title: string; description: string; action?: { label: string; onClick: () => void } }) {
  return (
    <div className="page-heading">
      <div>
        <div className="eyebrow">{eyebrow}</div>
        <h1>{title}</h1>
        <p>{description}</p>
      </div>
      {action && <button className="quiet-action" onClick={action.onClick}>{action.label}<ArrowRight size={16} /></button>}
    </div>
  )
}

function OverviewScreen({
  tasks,
  projects,
  commandText,
  setCommandText,
  selectedProjectId,
  setSelectedProjectId,
  isListening,
  isPlanning,
  toggleListening,
  submitCommand,
  onNavigate,
  apiState,
  modelStatus,
  systemStatus,
  capabilityCatalog,
  metrics,
  orbState,
  motionPaused,
  onSpeakText,
  onToast,
  pendingApprovalCount,
}: {
  tasks: Task[]
  projects: ApiProject[]
  commandText: string
  setCommandText: (value: string) => void
  selectedProjectId: string
  setSelectedProjectId: (id: string) => void
  isListening: boolean
  isPlanning: boolean
  toggleListening: () => void
  submitCommand: (event: FormEvent<HTMLFormElement>, mode: 'save' | 'plan', contextOptions: PlanContextOptions) => void | Promise<void>
  onNavigate: (page: PageKey) => void
  apiState: 'checking' | 'connected' | 'offline'
  modelStatus: ApiModelStatus | null
  systemStatus: ApiSystemControlState | null
  capabilityCatalog: ApiCapabilityCatalog | null
  metrics: ApiMetrics | null
  orbState: CoreOrbState
  motionPaused: boolean
  onSpeakText: (text: string) => void
  onToast: (message: string) => void
  pendingApprovalCount: number
}) {
  const [composerMode, setComposerMode] = useState<'plan' | 'save'>('plan')
  const [includePrefs, setIncludePrefs] = useState(false)
  const [includeProjectMemory, setIncludeProjectMemory] = useState(false)
  const [includeFileMeta, setIncludeFileMeta] = useState(false)

  const canPlan = apiState === 'connected' && Boolean(modelStatus?.configured) && !systemStatus?.emergency_stop
  const effectiveMode = composerMode === 'plan' && canPlan ? 'plan' : 'save'

  const runningTask = tasks.find((task) => task.status === 'Running')
  const plannedCount = tasks.filter((task) => task.plan_status === 'planned' && task.status !== 'Cancelled').length
  const dateLabel = new Intl.DateTimeFormat(undefined, { weekday: 'long', month: 'long', day: 'numeric' }).format(new Date())
  const installedCount = capabilityCatalog?.summary.installed ?? 0

  return (
    <div className="screen overview-screen">
      <PageHeading eyebrow={dateLabel.toUpperCase()} title="Your day, in focus." description="A clear view of what M.A.R.S is planning, what is discovered on your Mac, and what needs your approval." action={{ label: 'View activity', onClick: () => onNavigate('activity') }} />

      <section className="command-panel" aria-labelledby="command-title">
        <div className="command-content">
          <div className="command-kicker"><span className="command-live-dot" /> {systemStatus?.emergency_stop ? 'PAUSED · EMERGENCY STOP' : 'READY WHEN YOU ARE'}</div>
          <h2 id="command-title">What should we work on?</h2>
          <p>Let the Supervisor interpret your objective into a policy-checked plan, or save it directly to the queue.</p>
          <div className="composer-mode-row" role="group" aria-label="Request mode">
            <button
              type="button"
              className={'mode-pill' + (effectiveMode === 'plan' ? ' active' : '')}
              disabled={!canPlan}
              onClick={() => setComposerMode('plan')}
            >
              <Sparkle size={12} />Plan with Supervisor
            </button>
            <button
              type="button"
              className={'mode-pill' + (effectiveMode === 'save' ? ' active' : '')}
              onClick={() => setComposerMode('save')}
            >
              Quick save
            </button>
          </div>
          <form
            className="request-form"
            onSubmit={(event) => void submitCommand(event, effectiveMode, {
              project_id: selectedProjectId || null,
              include_personal_preferences: includePrefs,
              include_project_memory: Boolean(selectedProjectId) && includeProjectMemory,
              include_project_files_metadata: Boolean(selectedProjectId) && includeFileMeta,
            })}
          >
            <input value={commandText} onChange={(event) => setCommandText(event.target.value)} placeholder="Tell M.A.R.S what you need…" aria-label="Describe a task" />
            <button type="button" className={'voice-button' + (isListening ? ' listening' : '')} onClick={toggleListening} aria-label={isListening ? 'Stop voice input' : 'Start voice input'}>
              {isListening ? <Waveform size={19} weight="bold" /> : <Microphone size={19} weight="regular" />}
            </button>
            <button className="send-button" type="submit" disabled={isPlanning || !commandText.trim()} aria-label={effectiveMode === 'plan' ? 'Create and plan task with Supervisor' : 'Save request to queue'}>
              {isPlanning ? <Clock size={17} /> : <PaperPlaneRight size={18} weight="fill" />}
            </button>
          </form>
          <details className="composer-context-details">
            <summary>
              Context options
              {(selectedProjectId || includePrefs || includeProjectMemory || includeFileMeta) && (
                <span> · custom</span>
              )}
            </summary>
            <div className="composer-context-controls">
              <label htmlFor="composer-project">
                Project
                <select id="composer-project" value={selectedProjectId} onChange={(event) => setSelectedProjectId(event.currentTarget.value)}>
                  <option value="">None</option>
                  {projects.filter((project) => project.status === 'active').map((project) => (
                    <option key={project.id} value={project.id}>{project.name}</option>
                  ))}
                </select>
              </label>
              <label className="composer-check">
                <input type="checkbox" checked={includePrefs} onChange={(event) => setIncludePrefs(event.currentTarget.checked)} />
                <span>Personal preferences</span>
              </label>
              <label className="composer-check">
                <input type="checkbox" disabled={!selectedProjectId} checked={Boolean(selectedProjectId) && includeProjectMemory} onChange={(event) => setIncludeProjectMemory(event.currentTarget.checked)} />
                <span>Project memories</span>
              </label>
              <label className="composer-check">
                <input type="checkbox" disabled={!selectedProjectId} checked={Boolean(selectedProjectId) && includeFileMeta} onChange={(event) => setIncludeFileMeta(event.currentTarget.checked)} />
                <span>File names & sizes</span>
              </label>
            </div>
          </details>
          <div className="composer-note">
            <span>{isPlanning ? 'Supervisor is interpreting intent & checking policy…' : effectiveMode === 'plan' ? 'Enter to plan (plan only — no actions execute)' : 'Enter to save request'}</span>
            <span className="note-divider" />
            Context is opt-in only
          </div>
        </div>
        <div className="command-art">
          <JarvisCoreOrb
            state={orbState}
            size={236}
            paused={motionPaused}
            onClick={toggleListening}
            ariaLabel="Toggle M.A.R.S voice input"
          />
        </div>
      </section>

      <div className="overview-grid">
        <section className="content-section task-section">
          <div className="section-heading">
            <div><div className="section-title-row"><h2>In motion</h2><span className="soft-count">{runningTask ? '01' : '00'}</span></div><p>Tasks currently moving through the system</p></div>
            <button className="text-link" onClick={() => onNavigate('activity')}>All activity<ArrowRight size={15} /></button>
          </div>
          {runningTask ? <TaskCard task={runningTask} /> : <EmptyState title="No active executions" detail={plannedCount ? `${plannedCount} task plan${plannedCount === 1 ? ' is' : 's are'} ready to review in Activity.` : 'Submit a request above to create a policy-checked plan.'} />}
          <div className="task-summary-row">
            <div className="summary-item"><span className="summary-number">{plannedCount.toString().padStart(2, '0')}</span><span>Planned</span></div>
            <span className="summary-divider" />
            <div className="summary-item"><span className="summary-number">{tasks.filter((task) => task.status === 'Queued').length.toString().padStart(2, '0')}</span><span>Queued</span></div>
            <span className="summary-divider" />
            <button className="summary-item approval-summary" onClick={() => onNavigate('activity')}><span className="summary-number">{String(pendingApprovalCount).padStart(2, '0')}</span><span>Needs approval</span><ArrowUpRight size={14} /></button>
          </div>
        </section>

        <section className="content-section system-section">
          <div className="section-heading">
            <div><div className="section-title-row"><h2>System status</h2><span className={'status-label' + (apiState === 'connected' ? ' connected' : '')}><i className="status-dot" />{apiState === 'connected' ? 'API ONLINE' : 'LOCAL'}</span></div><p>Your M.A.R.S host at a glance</p></div>
            <button className="icon-more" aria-label="System status details" onClick={() => onNavigate('integrations')}><DotsThree size={21} /></button>
          </div>
          <div className="system-host-row">
            <div className="host-avatar"><Cpu size={19} /></div>
            <div><strong>MacBook Air M4</strong><span>Primary execution host</span></div>
            <span className="online-label"><i className="online-dot" />{systemStatus?.emergency_stop ? 'Paused' : 'Available'}</span>
          </div>
          <div className="system-list">
            <div className="system-row"><span><Brain size={16} />Model gateway</span><span className={modelStatus?.configured ? 'available-state' : 'unavailable-state'}>{modelStatus?.configured ? `${modelStatus.provider} configured` : apiState === 'connected' ? 'Provider not configured' : 'Unavailable'}</span></div>
            <div className="system-row"><span><Lightning size={16} />Host tools detected</span><span className={installedCount > 0 ? 'available-state' : 'unavailable-state'}>{capabilityCatalog ? `${installedCount} installed` : 'Offline'}</span></div>
            <div className="system-row"><span><Globe size={16} />Integrations</span><span className="unavailable-state">0 connected</span></div>
            <div className="system-row"><span><ShieldCheck size={16} />Policy engine</span><span className={apiState === 'connected' ? 'available-state' : 'unavailable-state'}>{apiState === 'connected' ? 'R0–R4 active' : 'Offline'}</span></div>
          </div>
          <button className="system-footer-link" onClick={() => onNavigate('capabilities')}>Inspect host capabilities<ArrowRight size={15} /></button>
        </section>
      </div>

      <section className="content-section workspace-preview">
        <div className="section-heading">
          <div><div className="section-title-row"><h2>Workspace</h2><span className="soft-count">{String(projects.length).padStart(2, '0')}</span></div><p>Projects and context close at hand</p></div>
          <button className="text-link" onClick={() => onNavigate('workspace')}>Open workspace<ArrowRight size={15} /></button>
        </div>
        <div className="workspace-strip">
          {projects.length ? projects.slice(0, 2).map((project, index) => <button className="workspace-tile" key={project.id} onClick={() => onNavigate('workspace')}>
            <span className="tile-overline"><span className={'tile-mark' + (index ? ' pale' : '')}>{index ? <FileText size={14} /> : <Sparkle size={14} />}</span>{project.status === 'active' ? 'ACTIVE PROJECT' : 'ARCHIVED PROJECT'}</span>
            <strong>{project.name}</strong>
            <span className="tile-description">{project.description || 'No project description yet.'}</span>
            <span className={'tile-bottom' + (project.status === 'archived' ? ' muted' : '')}><span className="tiny-status-dot" />{project.status === 'active' ? 'Active' : 'Archived'}<ArrowUpRight size={15} /></span>
          </button>) : <EmptyState title="No projects yet" detail="Create a workspace project to keep its context close at hand." />}
          <button className="workspace-add" onClick={() => onNavigate('workspace')}><span><Plus size={18} /></span><strong>Manage projects</strong><small>Open your local workspace</small></button>
        </div>
      </section>

      <div className="overview-bottom-grid">
        <section className="content-section memory-teaser">
          <div className="teaser-icon"><Brain size={19} /></div>
          <div className="teaser-copy"><h2>Memory, with you in control.</h2><p>Review the preferences you keep in your M.A.R.S profile.</p></div>
          <button className="circle-arrow" onClick={() => onNavigate('memory')} aria-label="Open memory"><ArrowRight size={17} /></button>
        </section>
        <section className="principle-note"><span className="principle-line" /><p>Every consequential action waits for your approval.</p><span className="principle-caption">USER CONTROL · ALWAYS</span></section>
      </div>
      <MorningBriefingCard apiState={apiState} metrics={metrics} onSpeakText={onSpeakText} onToast={onToast} />
    </div>
  )
}

function VoiceScreen({
  entries,
  commandText,
  isListening,
  isResponding,
  isSpeaking,
  locale,
  voiceCatalog,
  selectedVoice,
  voicePersona,
  rateWpm,
  autoSpeak,
  silenceDelayMs,
  wakeArmed,
  wakeCapturing,
  motionPaused,
  draftSource,
  onLocaleChange,
  onVoiceChange,
  onPersonaChange,
  onRateChange,
  onAutoSpeakChange,
  onSilenceDelayChange,
  onToggleWake,
  onCommandChange,
  onToggleListening,
  onAskMars,
  onSpeak,
  onStopSpeaking,
  onUseRequest,
  onClearHistory,
  onRemoveEntry,
}: {
  entries: ConversationEntry[]
  commandText: string
  isListening: boolean
  isResponding: boolean
  isSpeaking: boolean
  locale: string
  voiceCatalog: ApiVoiceCatalog | null
  selectedVoice: string
  voicePersona: 'jarvis' | 'neutral'
  rateWpm: number
  autoSpeak: boolean
  silenceDelayMs: number
  wakeArmed: boolean
  wakeCapturing: boolean
  motionPaused: boolean
  draftSource: 'voice' | 'text'
  onLocaleChange: (locale: string) => void
  onVoiceChange: (voice: string) => void
  onPersonaChange: (persona: 'jarvis' | 'neutral') => void
  onRateChange: (rate: number) => void
  onAutoSpeakChange: (enabled: boolean) => void
  onSilenceDelayChange: (ms: number) => void
  onToggleWake: () => void
  onCommandChange: (text: string) => void
  onToggleListening: () => void
  onAskMars: () => void
  onSpeak: (text: string) => void
  onStopSpeaking: () => void
  onUseRequest: (text: string, source: 'voice' | 'text') => void
  onClearHistory: () => void
  onRemoveEntry: (id: string) => void
}) {
  const knownLocales = [
    ['en-US', 'English (United States)'],
    ['en-IN', 'English (India)'],
    ['hi-IN', 'Hindi (India)'],
    ['en-GB', 'English (United Kingdom)'],
    ['es-ES', 'Spanish (Spain)'],
    ['fr-FR', 'French (France)'],
  ]

  return (
    <div className="screen voice-screen">
      <PageHeading eyebrow="VOICE CENTRE" title="Talk with M.A.R.S." description="Speak or type a message, review the draft, and send it to the configured model provider for a response." />
      <div className="voice-centre-grid">
        <section className="voice-control-card content-section">
          <div className="voice-state-line">
            <span className={'voice-state-mark' + (isListening ? ' listening' : '')}><Waveform size={19} /></span>
            <div><strong>{isListening ? 'Listening' : isResponding ? 'Thinking' : isSpeaking ? 'Speaking' : 'Ready'}</strong><span>{isListening ? 'Speak naturally, then stop listening.' : isResponding ? 'Waiting for the configured model provider.' : isSpeaking ? 'Read-aloud is active.' : 'Speech recognition runs on the current host.'}</span></div>
            <span className={'voice-state-dot' + (isListening || isResponding || isSpeaking ? ' active' : '')} />
          </div>
          <div className="voice-orb-inline">
            <JarvisCoreOrb
              size={156}
              paused={motionPaused}
              state={isSpeaking ? 'speaking' : isResponding ? 'thinking' : isListening || wakeCapturing ? 'listening' : wakeArmed ? 'armed' : 'idle'}
              onClick={onToggleListening}
            />
          </div>
          <button className={'voice-start-button' + (isListening ? ' active' : '')} onClick={onToggleListening}>
            <Microphone size={18} />{isListening ? 'Stop listening' : 'Push to talk'}
          </button>
          <button type="button" className={'voice-start-button' + (wakeArmed ? ' active' : '')} onClick={onToggleWake}>
            <Waveform size={18} />{wakeArmed ? 'Disarm wake word ("MARS")' : 'Arm always-on wake word ("MARS")'}
          </button>
          <label className="speech-locale-control">
            <span>Auto-execute silence ({(silenceDelayMs / 1000).toFixed(1)} s)</span>
            <input type="range" min={1000} max={3500} step={200} value={silenceDelayMs} onChange={(e) => onSilenceDelayChange(Number(e.currentTarget.value))} aria-label="Silence timeout before auto-execution" />
          </label>
          <label className="speech-locale-control"><span>Speech language</span><select value={locale} onChange={(event) => onLocaleChange(event.target.value)}>
            {knownLocales.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            {!knownLocales.some(([value]) => value === locale) && <option value={locale}>{locale}</option>}
          </select></label>
          <div className="jarvis-voice-box">
            <div className="jarvis-voice-header">
              <strong>JARVIS-style voice profile</strong>
              <button type="button" className="archive-project-button" onClick={() => onSpeak('At your service. M.A.R.S systems are online and standing by.')}>
                <SpeakerHigh size={12} /> Test voice
              </button>
            </div>
            <label className="speech-locale-control">
              <span>Persona</span>
              <select value={voicePersona} onChange={(e) => onPersonaChange(e.currentTarget.value as 'jarvis' | 'neutral')}>
                <option value="jarvis">JARVIS (composed British)</option>
                <option value="neutral">Neutral assistant</option>
              </select>
            </label>
            {voiceCatalog?.voices.length ? (
              <label className="speech-locale-control">
                <span>macOS voice</span>
                <select value={selectedVoice} onChange={(e) => onVoiceChange(e.currentTarget.value)}>
                  {voiceCatalog.voices.slice(0, 30).map((v) => (
                    <option key={`${v.name}-${v.locale}`} value={v.name}>
                      {v.name} ({v.locale}){v.is_recommended ? ' · JARVIS pick' : ''}
                    </option>
                  ))}
                </select>
              </label>
            ) : null}
            <label className="speech-locale-control">
              <span>Cadence ({rateWpm} wpm)</span>
              <input type="range" min={130} max={230} value={rateWpm} onChange={(e) => onRateChange(Number(e.currentTarget.value))} aria-label="Speech rate words per minute" />
            </label>
            <label className="check-option">
              <input type="checkbox" checked={autoSpeak} onChange={(e) => onAutoSpeakChange(e.currentTarget.checked)} />
              <span>Speak replies automatically</span>
            </label>
            <small>{voiceCatalog?.note ?? 'Uses built-in British speech (Daniel en-GB on macOS) or Web Speech fallback.'}</small>
          </div>
          <div className="voice-draft">
            <label className="voice-draft-label" htmlFor="voice-draft-input">MESSAGE</label>
            <textarea id="voice-draft-input" value={commandText} onChange={(event) => onCommandChange(event.target.value)} placeholder="Your transcript appears here. You can also type your request." />
            <div className="voice-draft-actions">
              <button disabled={!commandText.trim() || isResponding} onClick={onAskMars}>{isResponding ? 'M.A.R.S is responding…' : 'Send to M.A.R.S'}<ArrowRight size={14} /></button>
              {commandText && <button className="secondary-draft-action" onClick={() => onUseRequest(commandText, draftSource)}>Use as task request</button>}
            </div>
          </div>
          <p className="voice-local-note"><ShieldCheck size={15} />Submitted messages and up to 8 recent messages go to the configured model provider. Conversation history remains local; prompts are not stored by the gateway.</p>
        </section>
        <section className="voice-history content-section">
          <div className="section-heading"><div><h2>Conversation history</h2><p>Messages and responses, newest first</p></div><div className="voice-history-toolbar">{isSpeaking && <button className="text-link" onClick={onStopSpeaking}><Stop size={14} />Stop speaking</button>}{entries.length > 0 && <button className="text-link" onClick={onClearHistory}>Clear history</button>}</div></div>
          {entries.length ? <div className="voice-history-list">{entries.map((entry) => <article className={'voice-history-item' + (entry.role === 'assistant' ? ' assistant-message' : '')} key={entry.id}>
            <div className="voice-history-meta"><span>{entry.role === 'assistant' ? `M.A.R.S${entry.provider ? ` · ${entry.provider}` : ''}${entry.model ? ` · ${entry.model}` : ''}` : `${entry.source === 'voice' ? 'VOICE' : 'TEXT'} · YOU`}</span><time dateTime={entry.createdAt}>{new Date(entry.createdAt).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })}</time></div>
            <p>{entry.text}</p>
            <div className="voice-history-actions">{entry.role === 'assistant' ? <button onClick={() => onSpeak(entry.text)}><SpeakerHigh size={14} />Read aloud</button> : <button onClick={() => onUseRequest(entry.text, entry.source)}>Use as task request<ArrowRight size={13} /></button>}<button aria-label="Remove from conversation history" onClick={() => onRemoveEntry(entry.id)}><X size={15} /></button></div>
          </article>)}</div> : <EmptyState title="No conversation history yet" detail="Requests you submit from voice or text will appear here. You can remove individual items or clear the full history." />}
        </section>
      </div>
    </div>
  )
}

function TaskCard({ task }: { task: Task }) {
  return (
    <article className="task-card">
      <div className="task-card-icon"><Sparkle size={17} /></div>
      <div className="task-card-main">
        <div className="task-title-row"><h3>{task.title}</h3><span className={'task-status ' + task.status.toLowerCase()}><i />{task.status}</span></div>
        <p>{task.detail}</p>
        <div className="task-meta"><span><span className="agent-marker">M</span>{task.agent}</span><span className="meta-separator" /><span><Clock size={13} />{task.time}</span></div>
        {task.progress !== undefined && <div className="task-progress"><span style={{ width: task.progress + '%' }} /></div>}
      </div>
    </article>
  )
}

function ActivityScreen({ tasks, onToast, onCancelTask, onInspectTask, onResolveApproval, apiState, logMessage, approvals, approvalRequests, auditEvents }: {
  tasks: Task[]
  onToast: (message: string) => void
  onCancelTask: (task: Task) => void
  onInspectTask: (task: Task) => void
  onResolveApproval: (approvalId: string, decision: 'approve' | 'reject') => Promise<boolean>
  apiState: 'checking' | 'connected' | 'offline'
  logMessage: string
  approvals: ApiRegistry | null
  approvalRequests: ApiApprovalRequest[]
  auditEvents: ApiAuditEvent[]
}) {
  const [filter, setFilter] = useState<'All' | 'Planned' | TaskStatus>('All')
  const [resolvingApprovalId, setResolvingApprovalId] = useState<string | null>(null)
  const visibleTasks = filter === 'All'
    ? tasks
    : filter === 'Planned'
      ? tasks.filter((task) => task.plan_status === 'planned')
      : tasks.filter((task) => task.status === filter)
  const pendingApprovals = approvalRequests.filter((approval) => approval.status === 'pending')
  const resolvedApprovals = approvalRequests.filter((approval) => approval.status !== 'pending').slice(0, 10)
  const resolveApproval = async (approvalId: string, decision: 'approve' | 'reject') => {
    setResolvingApprovalId(approvalId)
    await onResolveApproval(approvalId, decision)
    setResolvingApprovalId(null)
  }
  return (
    <div className="screen">
      <PageHeading eyebrow="TASK HISTORY & GOVERNANCE" title="Activity" description="Inspect Supervisor plans, manage approvals, and audit consequential policy events." />
      <div className="activity-toolbar">
        <div className="filter-tabs" role="tablist" aria-label="Filter activity">
          {(['All', 'Planned', 'Queued', 'Running', 'Complete', 'Cancelled'] as const).map((option) => <button role="tab" aria-selected={filter === option} className={filter === option ? 'selected' : ''} key={option} onClick={() => setFilter(option)}>{option}</button>)}
        </div>
        <span className="preview-note"><i className="status-dot" />{apiState === 'connected' ? 'Live task data' : 'Local preview'}</span>
      </div>
      <p className="activity-data-note">{logMessage}</p>
      <section className="activity-list">
        {visibleTasks.map((task, index) => <div className="activity-row" key={task.id}>
          <div className={'activity-marker ' + task.status.toLowerCase()}>{task.status === 'Complete' ? <Check size={14} weight="bold" /> : task.status === 'Cancelled' ? <X size={14} /> : task.status === 'Running' ? <span /> : <Clock size={14} />}</div>
          <div className="activity-row-content">
            <div className="activity-title-line">
              <h2>{task.title}</h2>
              <div className="activity-badges">
                {task.plan_status === 'planned' && <span className="plan-pill">PLANNED</span>}
                {task.risk_level && <span className={'risk-badge risk-' + task.risk_level.toLowerCase()}>{task.risk_level}</span>}
                <span className={'task-status ' + task.status.toLowerCase()}><i />{task.status}</span>
              </div>
            </div>
            <p>{task.detail}</p>
            <div className="activity-row-meta">
              <span>{task.id}</span>
              <span>{task.agent}</span>
              {task.interaction_type && <span>{task.interaction_type}</span>}
              <span>{task.time}</span>
            </div>
            {task.progress !== undefined && <div className="task-progress activity-progress"><span style={{ width: task.progress + '%' }} /></div>}
          </div>
          <div className="activity-row-actions">
            <button type="button" className="inspect-task-btn" onClick={() => onInspectTask(task)}>
              {task.plan_status === 'planned' ? 'Inspect plan' : 'Inspect / Plan'}
            </button>
            {task.status === 'Queued' && apiState === 'connected'
              ? <button className="cancel-task" aria-label={'Cancel queued task: ' + task.title} title="Cancel queued task" onClick={() => onCancelTask(task)}><X size={14} />Cancel</button>
              : <button className="row-menu" aria-label={'More options for ' + task.title} onClick={() => onToast('Open Inspect to review task details and attachments.')}><DotsThree size={20} /></button>}
          </div>
          {index < visibleTasks.length - 1 && <span className="activity-connector" />}
        </div>)}
        {!visibleTasks.length && <EmptyState title="Nothing in this filter" detail="New task activity and Supervisor plans will appear here." />}
      </section>
      <section className="approval-inbox content-section">
        <div className="approval-inbox-heading"><div className="approval-symbol"><ShieldCheck size={20} /></div><div><h2>Approval inbox</h2><p>{approvals?.message ?? 'Start the local API to check the approval service.'}</p></div><span className="approval-count">{String(pendingApprovals.length).padStart(2, '0')}</span></div>
        {pendingApprovals.length ? <div className="approval-request-list">{pendingApprovals.map((approval) => <article className="approval-request" key={approval.id}>
          <div className="approval-request-heading">
            <h3>{approval.title}</h3>
            <div className="activity-badges">
              {approval.risk_level && <span className={'risk-badge risk-' + approval.risk_level.toLowerCase()}>{approval.risk_level}</span>}
              <span className="approval-needs-review">NEEDS REVIEW</span>
            </div>
          </div>
          <p>{approval.detail || 'No additional details were provided.'}</p>
          <div className="approval-request-meta">
            <span>{approval.source}</span>
            {approval.task_id && <span>{approval.task_id}</span>}
            {approval.bound_target && <span>Target: {approval.bound_target}</span>}
            {approval.action_hash && <span>Hash: {approval.action_hash.slice(0, 12)}</span>}
            {approval.expires_at && <span>Expires: {new Date(approval.expires_at).toLocaleString()}</span>}
          </div>
          <div className="approval-request-actions"><button disabled={apiState !== 'connected' || resolvingApprovalId !== null} onClick={() => void resolveApproval(approval.id, 'reject')}>Reject</button><button disabled={apiState !== 'connected' || resolvingApprovalId !== null} onClick={() => void resolveApproval(approval.id, 'approve')}>{resolvingApprovalId === approval.id ? 'Saving…' : 'Approve'}</button></div>
        </article>)}</div> : <EmptyState title="No approvals waiting" detail={apiState === 'connected' ? 'Policy-flagged R3 plan steps and requests from connected services will appear here. Decisions are single-use and bound to exact arguments.' : 'Connect the local API to load approval requests.'} />}
        {resolvedApprovals.length > 0 && <details className="approval-history"><summary>Recently resolved ({resolvedApprovals.length})</summary>{resolvedApprovals.map((approval) => <div className="approval-resolved" key={approval.id}><div><strong>{approval.title}</strong><span>{approval.source} · {new Date(approval.updated_at).toLocaleString()}{approval.action_hash ? ` · ${approval.action_hash.slice(0, 10)}` : ''}</span></div><b className={approval.status}>{approval.status}</b></div>)}</details>}
      </section>
      <section className="audit-panel content-section">
        <div className="section-heading">
          <div><h2>Audit history</h2><p>Append-only trail of tasks, Supervisor plans, policy decisions, provider checks, and emergency stop events</p></div>
          <span className="soft-count">{String(auditEvents.length).padStart(2, '0')}</span>
        </div>
        {auditEvents.length ? (
          <div className="audit-list">
            {auditEvents.slice(0, 25).map((event) => (
              <div className="audit-row" key={event.id}>
                <span className="audit-type">{event.event_type}</span>
                <p>{event.summary}</p>
                <div className="audit-meta">
                  {event.risk_level && <span className={'risk-badge risk-' + event.risk_level.toLowerCase()}>{event.risk_level}</span>}
                  {event.decision && <span className="audit-decision">{event.decision}</span>}
                  <time dateTime={event.created_at}>{new Date(event.created_at).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })}</time>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <EmptyState title="No audit events yet" detail={apiState === 'connected' ? 'Events appear here as you plan tasks, decide approvals, or toggle emergency stop.' : 'Connect the local API to view audit events.'} />
        )}
      </section>
    </div>
  )
}

function WorkspaceScreen({ projects, tasks, apiState, onCreateProject, onArchiveProject, onStartProjectTask, onToast }: {
  projects: ApiProject[]
  tasks: Task[]
  apiState: 'checking' | 'connected' | 'offline'
  onCreateProject: (name: string, description: string) => Promise<boolean>
  onArchiveProject: (projectId: string) => void
  onStartProjectTask: (projectId: string) => void
  onToast: (message: string) => void
}) {
  const [formOpen, setFormOpen] = useState(false)
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [filesByProject, setFilesByProject] = useState<Record<string, ApiProjectFile[]>>({})
  const [filesLoaded, setFilesLoaded] = useState<Record<string, boolean>>({})
  const [uploadingProjectId, setUploadingProjectId] = useState<string | null>(null)
  const fileInputs = useRef<Record<string, HTMLInputElement | null>>({})
  const projectIdsKey = projects.map((project) => project.id).join('|')

  useEffect(() => {
    let active = true
    void Promise.all(projects.map(async (project) => {
      try {
        return [project.id, await getMarsProjectFiles(project.id)] as const
      } catch {
        return [project.id, null] as const
      }
    })).then((results) => {
      if (!active) return
      const nextFiles: Record<string, ApiProjectFile[]> = {}
      const nextLoaded: Record<string, boolean> = {}
      for (const [projectId, records] of results) {
        nextLoaded[projectId] = true
        if (records) {
          nextFiles[projectId] = records
        }
      }
      setFilesByProject((current) => ({ ...current, ...nextFiles }))
      setFilesLoaded((current) => ({ ...current, ...nextLoaded }))
    })
    return () => { active = false }
  }, [projectIdsKey])

  const submitProject = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!name.trim()) return
    const created = await onCreateProject(name, description)
    if (created) {
      setName('')
      setDescription('')
      setFormOpen(false)
    }
  }

  const uploadProjectFile = async (projectId: string, file: File) => {
    setUploadingProjectId(projectId)
    try {
      const record = await uploadMarsProjectFile(projectId, file)
      setFilesByProject((current) => ({ ...current, [projectId]: [record, ...(current[projectId] ?? [])] }))
      setFilesLoaded((current) => ({ ...current, [projectId]: true }))
      onToast(`${record.filename} saved on the MARS host. It is not sent to a model automatically.`)
    } catch (error) {
      onToast(error instanceof Error ? error.message : 'The project file could not be uploaded.')
    } finally {
      setUploadingProjectId(null)
    }
  }

  const removeProjectFile = async (projectId: string, file: ApiProjectFile) => {
    try {
      await deleteMarsProjectFile(projectId, file.id)
      setFilesByProject((current) => ({
        ...current,
        [projectId]: (current[projectId] ?? []).filter((entry) => entry.id !== file.id),
      }))
      onToast(`${file.filename} removed from the MARS host.`)
    } catch {
      onToast('The project file could not be removed. Refresh the workspace and try again.')
    }
  }

  const fileSize = (bytes: number) => bytes < 1024 * 1024
    ? `${Math.max(1, Math.round(bytes / 1024))} KB`
    : `${(bytes / (1024 * 1024)).toFixed(1)} MB`

  return (
    <div className="screen">
      <PageHeading eyebrow="PROJECTS & CONTEXT" title="Workspace" description="Create projects and keep their source files on your MARS host. Research reports and generated assets need their services connected." action={{ label: formOpen ? 'Close form' : 'New project', onClick: () => setFormOpen((open) => !open) }} />
      <div className="workspace-summary"><div className="workspace-summary-copy"><span className="summary-eyebrow">LOCAL PROJECTS</span><h2>{projects.length ? `${projects.length} project${projects.length === 1 ? '' : 's'} in your workspace.` : 'Start with a project.'}</h2><p>Project names, descriptions, and uploaded files stay in the local M.A.R.S database. Files are not sent to a model automatically.</p></div><div className="workspace-orbit" aria-hidden="true"><div /><span /></div></div>
      {formOpen && <form className="project-form content-section" onSubmit={submitProject}>
        <label>Project name<input autoFocus required maxLength={120} value={name} onChange={(event) => setName(event.target.value)} placeholder="For example, M.A.R.S mobile app" /></label>
        <label>Description<textarea maxLength={2000} value={description} onChange={(event) => setDescription(event.target.value)} placeholder="What is this project about?" /></label>
        <div className="project-form-actions"><button type="button" className="quiet-action" onClick={() => setFormOpen(false)}>Cancel</button><button type="submit" className="project-create-button" disabled={!name.trim()}>Create project<ArrowRight size={14} /></button></div>
      </form>}
      <div className="project-grid">
        {projects.map((project, index) => <article className={'project-card' + (index === 0 && project.status === 'active' ? ' project-featured' : '')} key={project.id}>
          <div className="project-top"><span className={'project-icon' + (project.status === 'archived' ? ' muted-icon' : '')}><FolderOpen size={18} /></span><span className={'project-state' + (project.status === 'archived' ? ' example-state' : '')}><i className="status-dot" />{project.status}</span></div>
          <div className="project-content"><span className="project-type">LOCAL PROJECT · {project.status.toUpperCase()}</span><h2>{project.name}</h2><p>{project.description || 'No description provided.'}</p></div>
          <div className="project-bottom"><span><FileText size={14} />{filesLoaded[project.id] ? `${(filesByProject[project.id] ?? []).length} file${(filesByProject[project.id] ?? []).length === 1 ? '' : 's'}` : 'Loading files'} · {tasks.filter((task) => task.project_id === project.id).length} task{tasks.filter((task) => task.project_id === project.id).length === 1 ? '' : 's'}</span><div className="project-actions">
            <input ref={(element) => { fileInputs.current[project.id] = element }} className="project-file-input" type="file" accept=".csv,.docx,.heic,.heif,.jpeg,.jpg,.json,.md,.pdf,.png,.txt,.webp" onChange={(event) => { const file = event.currentTarget.files?.[0]; if (file) void uploadProjectFile(project.id, file); event.currentTarget.value = '' }} />
            {project.status === 'active' && <button className="archive-project-button" onClick={() => onStartProjectTask(project.id)}>Plan task</button>}
            {project.status === 'active' && <button className="archive-project-button" disabled={uploadingProjectId === project.id} onClick={() => fileInputs.current[project.id]?.click()}>{uploadingProjectId === project.id ? 'Uploading…' : 'Add file'}</button>}
            {project.status === 'active' && <button className="archive-project-button" onClick={() => onArchiveProject(project.id)}>Archive</button>}
          </div></div>
          {(filesByProject[project.id] ?? []).length > 0 && <div className="project-files">{filesByProject[project.id].map((file) => <div className="project-file-row" key={file.id}><button className="project-file-download" onClick={() => downloadMarsProjectFile(project.id, file.id)}><span>{file.filename}</span><small>{fileSize(file.size_bytes)}</small></button><button className="project-file-remove" aria-label={`Remove ${file.filename}`} onClick={() => void removeProjectFile(project.id, file)}>×</button></div>)}</div>}
        </article>)}
        {!projects.length && <div className="project-empty"><EmptyState title="No projects yet" detail="Create a project to start keeping its context in M.A.R.S." /></div>}
        <button className="project-card project-new" onClick={() => setFormOpen(true)}><span className="new-project-mark"><Plus size={21} /></span><strong>New project</strong><span>Save local project context</span></button>
      </div>
      <div className="workspace-note"><ShieldCheck size={16} /><span>Project files stay on this host and are not sent to a model automatically. Research, creative briefs, and generated assets are stored locally.</span></div>
      <ResearchCreativeAssetsPanel apiState={apiState} projects={projects} onToast={onToast} />
    </div>
  )
}

function IntegrationsScreen({ onToast, modelStatus, systemStatus, apiState, registry, onToggleEmergencyStop, onRefreshAudit }: {
  onToast: (message: string) => void
  modelStatus: ApiModelStatus | null
  systemStatus: ApiSystemControlState | null
  apiState: 'checking' | 'connected' | 'offline'
  registry: ApiRegistry | null
  onToggleEmergencyStop: (stop: boolean, reason?: string) => Promise<void>
  onRefreshAudit: () => void
}) {
  const [probing, setProbing] = useState(false)
  const [probeResult, setProbeResult] = useState<{ ok: boolean; text: string } | null>(null)
  const [stopReason, setStopReason] = useState('')

  const runProbe = async () => {
    if (probing) return
    setProbing(true)
    setProbeResult(null)
    try {
      const result: ApiModelProbeResponse = await probeMarsModelProvider()
      setProbeResult({ ok: true, text: result.detail })
      onRefreshAudit()
    } catch (error) {
      setProbeResult({
        ok: false,
        text: error instanceof Error ? error.message : 'Provider probe failed.',
      })
    } finally {
      setProbing(false)
    }
  }

  return (
    <div className="screen">
      <PageHeading eyebrow="CONTROL CENTRE & INTEGRATIONS" title="Connected tools" description="Manage model providers, safety controls, and permissioned integrations. No external app connector is registered yet." />
      <section className="provider-panel content-section">
        <div className="section-heading">
          <div><h2>Model providers</h2><p>Backend-only credentials and local token allowance</p></div>
          <div className="provider-heading-actions">
            <button
              type="button"
              className="archive-project-button"
              disabled={apiState !== 'connected' || !modelStatus?.configured || Boolean(systemStatus?.emergency_stop) || probing}
              onClick={() => void runProbe()}
            >
              {probing ? 'Testing…' : 'Test connection'}
            </button>
            <span className={'status-label' + (modelStatus?.configured ? ' connected' : '')}><i className="status-dot" />{modelStatus?.configured ? 'CONFIGURED' : apiState === 'connected' ? 'NOT CONFIGURED' : 'API UNAVAILABLE'}</span>
          </div>
        </div>
        {probeResult && (
          <p className={'probe-result' + (probeResult.ok ? ' ok' : ' fail')} role="status">
            {probeResult.text}
          </p>
        )}
        {modelStatus ? <>
          <div className="provider-summary"><strong>{modelStatus.provider}</strong><span>{modelStatus.model}</span><span>{modelStatus.tokens_today.toLocaleString()} / {modelStatus.daily_token_limit.toLocaleString()} tokens today</span></div>
          <div className="provider-usage" role="progressbar" aria-label="Today's model token allowance" aria-valuemin={0} aria-valuemax={modelStatus.daily_token_limit} aria-valuenow={modelStatus.tokens_today}><span style={{ width: `${Math.min(100, modelStatus.daily_token_limit ? modelStatus.tokens_today / modelStatus.daily_token_limit * 100 : 0)}%` }} /></div>
          <div className="provider-list">{modelStatus.providers.map((provider) => {
            const active = provider.configured && provider.enabled
            const state = !provider.configured ? 'Not configured' : active ? provider.role === 'primary' ? 'Enabled · primary' : 'Enabled fallback' : provider.role === 'optional' ? 'Configured · selectable' : 'Configured · disabled'
            return <div className="provider-row" key={provider.provider}><div><strong>{provider.provider}</strong><span>{provider.model}</span></div><span className={active ? 'available-state' : 'unavailable-state'}>{state}</span></div>
          })}</div>
        </> : <div className="provider-unavailable">{apiState === 'connected' ? 'Provider status could not be loaded from the local API.' : 'Start the local API to see configured providers and usage.'}</div>}
      </section>
      <section className="safety-panel content-section">
        <div className="section-heading">
          <div>
            <h2>Safety & emergency stop</h2>
            <p>Immediately pause all Supervisor planning and model gateway requests on this host.</p>
          </div>
          <span className={'safety-state-pill' + (systemStatus?.emergency_stop ? ' stopped' : ' active')}>
            {systemStatus?.emergency_stop ? 'STOPPED' : 'ACTIVE'}
          </span>
        </div>
        <div className="safety-controls">
          {!systemStatus?.emergency_stop ? (
            <>
              <input
                type="text"
                value={stopReason}
                maxLength={400}
                onChange={(event) => setStopReason(event.currentTarget.value)}
                placeholder="Optional reason for pausing (recorded in audit log)"
                aria-label="Emergency stop reason"
              />
              <button
                type="button"
                className="emergency-stop-btn"
                disabled={apiState !== 'connected'}
                onClick={() => { void onToggleEmergencyStop(true, stopReason); setStopReason('') }}
              >
                <ShieldWarning size={15} />Emergency stop
              </button>
            </>
          ) : (
            <button
              type="button"
              className="resume-btn"
              disabled={apiState !== 'connected'}
              onClick={() => void onToggleEmergencyStop(false)}
            >
              <ShieldCheck size={15} />Resume M.A.R.S
            </button>
          )}
        </div>
      </section>
      <div className="integration-intro"><div className="integration-intro-icon"><GearSix size={21} /></div><div><strong>One permissioned connection layer.</strong><p>{registry?.message ?? 'Integration status is unavailable until the local API connects.'} Official APIs and supported connectors will show their scopes, health, and risk level here.</p></div><span className="integration-zero">{registry ? String(registry.items.length).padStart(2, '0') : '—'} <small>CONNECTED</small></span></div>
      <div className="integration-list">
        {integrationNames.map((name, index) => <article className="integration-row" key={name}>
          <div className={'integration-brand brand-' + index}>{integrationIcon(index)}</div>
          <div className="integration-copy"><h2>{name}</h2><p>{integrationDescription(name)}</p></div>
          <span className="integration-not-connected"><i />Not connected</span>
          <button className="integration-action" onClick={() => onToast(name + ' setup will be enabled when its backend connector is implemented.')}>Set up<ArrowRight size={15} /></button>
        </article>)}
      </div>
      <div className="integration-security"><ShieldCheck size={18} /><p>Every connector and MCP tool call goes through the M.A.R.S Tool Broker and policy layer. An integration does not grant blanket access to an account.</p></div>
      <ExtensionsAndMcpPanel apiState={apiState} onRefreshApprovals={onRefreshAudit} onToast={onToast} />
    </div>
  )
}

function integrationIcon(index: number) {
  const Icon = [CalendarBlank, FileText, ChatCircleText, Code, Globe, Pulse][index] ?? GearSix
  return <Icon size={20} weight="regular" />
}

function integrationDescription(name: string) {
  const descriptions: Record<string, string> = {
    'Google Calendar': 'Events, availability, and approved scheduling',
    Gmail: 'Search, read, draft, and send with approval',
    Slack: 'Authorised channels, threads, and approved replies',
    GitHub: 'Repositories, issues, pull requests, and CI status',
    Framer: 'Site projects, CMS content, previews, and publishing',
    Discord: 'Permitted channels, threads, and messages',
  }
  return descriptions[name] ?? 'A permission-scoped application connection'
}


function MemoryScreen({ memories, projects, apiState, projectMemoryRevision, onSave, onUpdate, onRemove }: {
  memories: MemoryEntry[]
  projects: ApiProject[]
  apiState: 'checking' | 'connected' | 'offline'
  projectMemoryRevision: number
  onSave: (text: string) => Promise<boolean>
  onUpdate: (id: string, text: string) => Promise<boolean>
  onRemove: (id: string) => Promise<void>
}) {
  const [draft, setDraft] = useState('')
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editDraft, setEditDraft] = useState('')
  const [selectedProjectId, setSelectedProjectId] = useState(projects[0]?.id ?? '')
  const [projectMemories, setProjectMemories] = useState<Record<string, ApiProjectMemory[]>>({})
  const [projectMemoryDraft, setProjectMemoryDraft] = useState('')
  const [editingProjectMemoryId, setEditingProjectMemoryId] = useState<string | null>(null)
  const [projectMemoryEditDraft, setProjectMemoryEditDraft] = useState('')
  const [projectMemoryError, setProjectMemoryError] = useState('')
  const currentProject = projects.find((project) => project.id === selectedProjectId)
  const currentProjectMemories = projectMemories[selectedProjectId] ?? []

  useEffect(() => {
    if (!projects.some((project) => project.id === selectedProjectId)) {
      setSelectedProjectId(projects[0]?.id ?? '')
    }
  }, [projects, selectedProjectId])

  useEffect(() => {
    if (!selectedProjectId || apiState !== 'connected') return
    let active = true
    const refresh = async () => {
      try {
        const records = await getMarsProjectMemories(selectedProjectId)
        if (active) {
          setProjectMemories((current) => ({ ...current, [selectedProjectId]: records }))
          setProjectMemoryError('')
        }
      } catch {
        if (active) setProjectMemoryError('Project memories could not be loaded. Reconnect the local API and try again.')
      }
    }
    void refresh()
    return () => { active = false }
  }, [selectedProjectId, apiState, projectMemoryRevision])

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (await onSave(draft)) setDraft('')
  }
  const submitEdit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (editingId && await onUpdate(editingId, editDraft)) {
      setEditingId(null)
      setEditDraft('')
    }
  }
  const submitProjectMemory = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!selectedProjectId || !projectMemoryDraft.trim()) return
    try {
      const created = await createMarsProjectMemory(selectedProjectId, projectMemoryDraft)
      setProjectMemories((current) => ({
        ...current,
        [selectedProjectId]: [created, ...(current[selectedProjectId] ?? [])],
      }))
      setProjectMemoryDraft('')
      setProjectMemoryError('')
    } catch {
      setProjectMemoryError('Project memory could not be saved. Check the local API and try again.')
    }
  }
  const submitProjectMemoryEdit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!selectedProjectId || !editingProjectMemoryId || !projectMemoryEditDraft.trim()) return
    try {
      const updated = await updateMarsProjectMemory(selectedProjectId, editingProjectMemoryId, projectMemoryEditDraft)
      setProjectMemories((current) => ({
        ...current,
        [selectedProjectId]: (current[selectedProjectId] ?? [])
          .map((entry) => entry.id === updated.id ? updated : entry)
          .sort((a, b) => b.updated_at.localeCompare(a.updated_at)),
      }))
      setEditingProjectMemoryId(null)
      setProjectMemoryEditDraft('')
      setProjectMemoryError('')
    } catch {
      setProjectMemoryError('Project memory could not be updated. Refresh the list and try again.')
    }
  }
  const removeProjectMemory = async (memoryId: string) => {
    if (!selectedProjectId) return
    try {
      await deleteMarsProjectMemory(selectedProjectId, memoryId)
      setProjectMemories((current) => ({
        ...current,
        [selectedProjectId]: (current[selectedProjectId] ?? []).filter((entry) => entry.id !== memoryId),
      }))
      if (editingProjectMemoryId === memoryId) {
        setEditingProjectMemoryId(null)
        setProjectMemoryEditDraft('')
      }
      setProjectMemoryError('')
    } catch {
      setProjectMemoryError('Project memory could not be deleted. Refresh the list and try again.')
    }
  }
  return (
    <div className="screen">
      <PageHeading eyebrow="PERSONALISATION" title="Memory" description="Manage personal preferences and project-specific notes on the MARS host. Memories are editable and are not sent to model providers." />
      <div className="memory-layout">
        <section className="memory-main content-section">
          <div className="section-heading"><div><h2>Personal preferences</h2><p>Context you choose to keep for future work</p></div><span className="memory-count">{String(memories.length).padStart(2, '0')}</span></div>
          <form className="memory-form" onSubmit={(event) => void submit(event)}><input maxLength={2000} value={draft} onChange={(event) => setDraft(event.target.value)} placeholder="For example, keep project updates concise…" aria-label="New personal preference" /><button type="submit" disabled={!draft.trim() || apiState !== 'connected'}><Plus size={16} />Save preference</button></form>
          {apiState !== 'connected' && <p className="memory-sync-note">Connect the local API to add, edit, or remove preferences. Your existing items remain visible.</p>}
          {memories.length ? <div className="memory-list">{memories.map((entry) => <article className="memory-item" key={entry.id}><div className="memory-item-icon"><Brain size={16} /></div>{editingId === entry.id ? <form className="memory-edit-form" onSubmit={(event) => void submitEdit(event)}><input autoFocus maxLength={2000} value={editDraft} onChange={(event) => setEditDraft(event.target.value)} aria-label="Edit personal preference" /><button type="submit" disabled={!editDraft.trim() || apiState !== 'connected'}>Save</button><button type="button" className="memory-cancel-edit" onClick={() => { setEditingId(null); setEditDraft('') }}>Cancel</button></form> : <><p>{entry.text}</p><div className="memory-item-actions"><button disabled={apiState !== 'connected'} onClick={() => { setEditingId(entry.id); setEditDraft(entry.text) }}>Edit</button><button aria-label="Delete preference" disabled={apiState !== 'connected'} onClick={() => void onRemove(entry.id)}><X size={16} /></button></div></>}</article>)}</div> : <EmptyState title="Your profile is yours to shape" detail="Add a preference when you want M.A.R.S to remember how you like to work." />}
          <div className="project-memory-section">
            <div className="section-heading"><div><h2>Project memories</h2><p>Decisions and context scoped to one project</p></div><span className="memory-count">{String(currentProjectMemories.length).padStart(2, '0')}</span></div>
            {projects.length > 0 ? <>
              <label className="project-memory-select-label">Project<select className="project-memory-select" value={selectedProjectId} onChange={(event) => { setSelectedProjectId(event.currentTarget.value); setEditingProjectMemoryId(null); setProjectMemoryEditDraft('') }}>{projects.map((project) => <option value={project.id} key={project.id}>{project.name}{project.status === 'archived' ? ' · archived' : ''}</option>)}</select></label>
              <form className="memory-form" onSubmit={(event) => void submitProjectMemory(event)}><input maxLength={2000} value={projectMemoryDraft} onChange={(event) => setProjectMemoryDraft(event.target.value)} placeholder="Record a decision or useful project detail…" aria-label="New project memory" /><button type="submit" disabled={!projectMemoryDraft.trim() || apiState !== 'connected' || currentProject?.status !== 'active'}><Plus size={16} />Save note</button></form>
              {apiState !== 'connected' && <p className="memory-sync-note">Connect the local API to manage project memories. Existing notes remain visible.</p>}
              {projectMemoryError && <p className="memory-sync-note" role="status">{projectMemoryError}</p>}
              {currentProjectMemories.length ? <div className="memory-list">{currentProjectMemories.map((entry) => <article className="memory-item" key={entry.id}><div className="memory-item-icon"><Brain size={16} /></div>{editingProjectMemoryId === entry.id ? <form className="memory-edit-form" onSubmit={(event) => void submitProjectMemoryEdit(event)}><input autoFocus maxLength={2000} value={projectMemoryEditDraft} onChange={(event) => setProjectMemoryEditDraft(event.target.value)} aria-label="Edit project memory" /><button type="submit" disabled={!projectMemoryEditDraft.trim() || apiState !== 'connected'}>Save</button><button type="button" className="memory-cancel-edit" onClick={() => { setEditingProjectMemoryId(null); setProjectMemoryEditDraft('') }}>Cancel</button></form> : <><p>{entry.text}</p><div className="memory-item-actions"><button disabled={apiState !== 'connected'} onClick={() => { setEditingProjectMemoryId(entry.id); setProjectMemoryEditDraft(entry.text) }}>Edit</button><button aria-label="Delete project memory" disabled={apiState !== 'connected'} onClick={() => void removeProjectMemory(entry.id)}><X size={16} /></button></div></>}</article>)}</div> : <EmptyState title={currentProject ? 'No project notes yet' : 'Choose a project'} detail={currentProject ? 'Save a decision or detail so it stays with this project.' : 'Create a project in Workspace to keep its memories here.'} />}
            </> : <EmptyState title="Create a project first" detail="Project-specific memories are grouped by project in Workspace." />}
          </div>
        </section>
        <aside className="memory-side">
          <div className="memory-side-heading"><ShieldCheck size={18} /><span>Privacy controls</span></div>
          <h2>Memory stays editable.</h2>
          <p>Preferences sync across connected M.A.R.S devices. Project memories stay with their project. Neither is added to Voice Centre prompts or sent to model providers.</p>
          <div className="memory-control-row"><span>Personal profile</span><strong>{apiState === 'connected' ? 'On MARS host' : 'Offline · read only'}</strong></div>
          <div className="memory-control-row"><span>Project memories</span><strong>{apiState === 'connected' ? `${projects.length} projects` : 'Offline · read only'}</strong></div>
          <div className="memory-control-row"><span>Host sync</span><strong>{apiState === 'connected' ? 'Connected' : 'Offline'}</strong></div>
        </aside>
      </div>
    </div>
  )
}

function CapabilitiesScreen({ onToast, catalog, apiState, isRefreshing, onRefresh, onOpenIntegrations }: {
  onToast: (message: string) => void
  catalog: ApiCapabilityCatalog | null
  apiState: 'checking' | 'connected' | 'offline'
  isRefreshing: boolean
  onRefresh: () => void
  onOpenIntegrations: () => void
}) {
  const [category, setCategory] = useState<'all' | ApiCapabilityCategory>('all')
  const [gapQuery, setGapQuery] = useState('')
  const [gapReport, setGapReport] = useState<ApiCapabilityGapReport | null>(null)
  const [checkingGaps, setCheckingGaps] = useState(false)

  const items = catalog?.items ?? []
  const filteredItems = category === 'all' ? items : items.filter((item) => item.category === category)

  const runGapCheck = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const requirements = gapQuery.split(',').map((part) => part.trim()).filter(Boolean)
    if (!requirements.length || checkingGaps) return
    setCheckingGaps(true)
    try {
      const report = await checkMarsCapabilityGaps(requirements)
      setGapReport(report)
    } catch {
      onToast('Could not run capability gap analysis.')
    } finally {
      setCheckingGaps(false)
    }
  }

  const categoryLabels: Array<['all' | ApiCapabilityCategory, string]> = [
    ['all', 'All'],
    ['system_service', 'Services'],
    ['cli_tool', 'CLI tools'],
    ['ai_agent', 'AI agents'],
    ['desktop_app', 'Apps'],
    ['integration', 'Integrations'],
  ]

  return (
    <div className="screen">
      <PageHeading
        eyebrow="CAPABILITY INTELLIGENCE"
        title="What M.A.R.S can do"
        description="Live runtime services and read-only host discovery on this Mac. Detecting an app or CLI tool does not connect or authorise it."
        action={{ label: isRefreshing ? 'Scanning…' : 'Refresh host scan', onClick: onRefresh }}
      />
      <div className="capability-overview">
        <div className="capability-overview-mark"><Lightning size={20} /></div>
        <div>
          <strong>{catalog ? `${catalog.host_os} (${catalog.host_arch}) · ${catalog.summary.available ?? 0} available · ${catalog.summary.installed ?? 0} installed locally · ${catalog.summary.not_connected ?? 0} disconnected · ${catalog.summary.missing ?? 0} missing` : 'Capability status unavailable'}</strong>
          <p>{catalog?.message ?? 'Connect the local API to run read-only capability discovery.'}</p>
        </div>
        <button type="button" className="archive-project-button" onClick={onOpenIntegrations}>Integrations</button>
      </div>

      <section className="gap-checker content-section">
        <div className="section-heading">
          <div><h2>Capability gap check</h2><p>Compare comma-separated requirements against what is actually available on this host</p></div>
        </div>
        <form className="memory-form" onSubmit={(event) => void runGapCheck(event)}>
          <input
            value={gapQuery}
            onChange={(event) => setGapQuery(event.currentTarget.value)}
            placeholder="For example: ffmpeg, davinci resolve, playwright, gmail, framer"
            aria-label="Required capabilities to check"
          />
          <button type="submit" disabled={!gapQuery.trim() || apiState !== 'connected' || checkingGaps}>
            {checkingGaps ? 'Checking…' : 'Check gaps'}
          </button>
        </form>
        {gapReport && (
          <ul className="gap-list">
            {gapReport.gaps.map((gap) => (
              <li className={'gap-row gap-' + gap.status} key={gap.requirement}>
                <div className="gap-row-top">
                  <strong>{gap.requirement}{gap.matched_name ? ` → ${gap.matched_name}` : ''}</strong>
                  <span className={'gap-status-badge ' + gap.status}>{gap.status.replaceAll('_', ' ')}</span>
                </div>
                <p>{gap.detail}</p>
                <small>{gap.recommendation}</small>
              </li>
            ))}
          </ul>
        )}
      </section>

      <div className="capability-filter-bar">
        <div className="filter-tabs" role="tablist" aria-label="Filter capabilities by category">
          {categoryLabels.map(([id, label]) => (
            <button role="tab" aria-selected={category === id} className={category === id ? 'selected' : ''} key={id} onClick={() => setCategory(id)}>{label}</button>
          ))}
        </div>
        {catalog && <span className="preview-note">Scanned {new Date(catalog.scanned_at).toLocaleTimeString()}</span>}
      </div>

      <section className="capability-list">
        {filteredItems.map((capability, index) => (
          <article className="capability-row" key={capability.id}>
            <div className={'capability-number number-' + (index % 4 + 1)}>{String(index + 1).padStart(2, '0')}</div>
            <div className="capability-copy">
              <span>{capability.category.replaceAll('_', ' ')} · {capability.source === 'host_probe' ? 'HOST PROBE' : 'RUNTIME'}{capability.version ? ` · ${capability.version}` : ''}</span>
              <h2>{capability.name}</h2>
              <p>{capability.detail}{capability.install_hint && capability.status === 'missing' ? ` Hint: ${capability.install_hint}` : ''}</p>
            </div>
            <span className={'risk-badge risk-' + capability.risk_level.toLowerCase()}>{capability.risk_level}</span>
            <span className={'capability-state ' + (capability.status === 'available' || capability.status === 'enabled' ? 'ready' : capability.status === 'installed' ? 'partial' : 'unavailable')}>
              <i />{capability.status.replaceAll('_', ' ')}
            </span>
            <button className="capability-more" aria-label={'More about ' + capability.name} onClick={() => onToast(capability.detail)}><ArrowUpRight size={17} /></button>
          </article>
        ))}
        {catalog && !filteredItems.length && <EmptyState title="Nothing in this category" detail="Choose another category filter to view discovered capabilities." />}
        {!catalog && <EmptyState title="Capability status unavailable" detail="Start the local API and refresh to load the current registry." />}
      </section>
      <div className="capability-principle"><div className="principle-icon"><ShieldCheck size={20} /></div><div><strong>Models can recommend an action. Only policy can authorise one.</strong><p>The capability registry, host probes, Tool Broker, and R0–R4 policy engine remain separate from model reasoning.</p></div></div>
      <ToolsAndAgentsPanel apiState={apiState} onToast={onToast} />
    </div>
  )
}

function EmptyState({ title, detail }: { title: string; detail: string }) {
  return <div className="empty-state"><span className="empty-state-mark"><span /></span><div><h3>{title}</h3><p>{detail}</p></div></div>
}


export default App

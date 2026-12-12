import { useCallback, useEffect, useState, type ReactNode } from 'react'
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
} from 'react-native'
import { StatusBar } from 'expo-status-bar'
import * as SecureStore from 'expo-secure-store'

type Task = {
  id: string
  title: string
  detail: string
  status: 'queued' | 'running' | 'complete' | 'cancelled'
  agent: string
  created_at: string
}

const URL_KEY = 'mars.remote.api-url'
const TOKEN_KEY = 'mars.remote.api-token'
function isTailscaleIpv4(host: string) {
  const octets = host.split('.').map(Number)
  return octets.length === 4
    && octets.every((octet) => Number.isInteger(octet) && octet >= 0 && octet <= 255)
    && octets[0] === 100
    && octets[1] >= 64
    && octets[1] <= 127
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
  if (!isLoopback && !isTailnetIp) {
    throw new Error('Use the Mac’s Tailscale IPv4 address or localhost for simulator development.')
  }
  if (isTailnetIp && parsed.protocol !== 'http:') throw new Error('Use the Tailscale IPv4 address over HTTP inside the private tailnet.')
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
  return response.json() as Promise<T>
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
  const [objective, setObjective] = useState('')
  const [connectionState, setConnectionState] = useState<'setup' | 'checking' | 'connected' | 'offline'>('setup')
  const [busy, setBusy] = useState(false)
  const [refreshing, setRefreshing] = useState(false)
  const [message, setMessage] = useState('')
  const [lastUpdated, setLastUpdated] = useState('')

  useEffect(() => {
    let active = true
    void (async () => {
      try {
        const [savedUrl, savedToken] = await Promise.all([
          SecureStore.getItemAsync(URL_KEY),
          SecureStore.getItemAsync(TOKEN_KEY),
        ])
        if (active) {
          setBaseUrl(savedUrl ?? '')
          setUrlDraft(savedUrl ?? '')
          setToken(savedToken ?? '')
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
      const remoteTasks = await apiRequest<Task[]>(baseUrl, token, '/api/v1/tasks?limit=100')
      setTasks(remoteTasks)
      setConnectionState('connected')
      setMessage('')
      setLastUpdated(new Date().toISOString())
    } catch (error) {
      setConnectionState('offline')
      setMessage(error instanceof Error ? error.message : 'Could not reach the MARS host.')
    } finally {
      setRefreshing(false)
    }
  }, [baseUrl, token])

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
      await Promise.all([
        SecureStore.setItemAsync(URL_KEY, cleanUrl),
        SecureStore.setItemAsync(TOKEN_KEY, nextToken),
      ])
      setBaseUrl(cleanUrl)
      setUrlDraft(cleanUrl)
      setToken(nextToken)
      setTokenDraft('')
      setMessage('Connection details saved securely on this device.')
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
          void Promise.all([SecureStore.deleteItemAsync(URL_KEY), SecureStore.deleteItemAsync(TOKEN_KEY)])
            .then(() => {
              setBaseUrl('')
              setUrlDraft('')
              setToken('')
              setTokenDraft('')
              setTasks([])
              setConnectionState('setup')
              setMessage('Saved connection removed from this device.')
            })
            .catch(() => setMessage('Secure connection details could not be removed.'))
        },
      },
    ])
  }

  const createTask = async () => {
    const cleanObjective = objective.trim()
    if (!cleanObjective || !baseUrl || !token) return
    setBusy(true)
    setMessage('')
    try {
      const created = await apiRequest<Task>(baseUrl, token, '/api/v1/tasks', {
        method: 'POST',
        body: JSON.stringify({ objective: cleanObjective }),
      })
      setTasks((current) => [created, ...current.filter((task) => task.id !== created.id)])
      setObjective('')
      setMessage('Request saved on the MARS host. Execution is not enabled in this phase.')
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

  const connected = connectionState === 'connected'

  return (
    <SafePage>
      <StatusBar style="light" />
      <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={styles.flex}>
        <ScrollView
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
              <Pressable accessibilityRole="button" onPress={() => void saveConnection()} style={styles.primaryButton}><Text style={styles.primaryButtonText}>Save connection</Text></Pressable>
              {token ? <Pressable accessibilityRole="button" onPress={forgetConnection} style={styles.secondaryButton}><Text style={styles.secondaryButtonText}>Forget</Text></Pressable> : null}
            </View>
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
            <Pressable accessibilityRole="button" disabled={!objective.trim() || !token || busy} onPress={() => void createTask()} style={[styles.primaryButton, styles.submitButton, (!objective.trim() || !token || busy) && styles.disabledButton]}>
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

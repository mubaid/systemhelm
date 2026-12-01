import axios from 'axios'
import type {
  LoginRequest,
  LoginResponse,
  MfaStatusResponse,
  MfaSetupResponse,
  MfaActivateResponse,
  SystemStatsResponse,
  SystemInfo,
  ServiceInfo,
  ServiceActionRequest,
  ProcessInfo,
  ProcessKillRequest,
  AptUpdateStatus,
  CronEntry,
  CronCreateRequest,
  CronRunResult,
  StorageInfo,
  UsersAndGroups,
  LogEntry,
  TimerInfo,
  FirewallResponse,
  UFWRuleCreate,
  FileInfo,
  FileContent,
  FileRename,
  FileCreate,
  FilePermissions,
  FileArchive,
  FileZip,
  FileZipCheck,
  ContainerInfo,
  ContainerStats,
  ContainerInspect,
  ContainerControlRequest,
  ImageInfo,
  ImagePullRequest,
  NetworkInfo,
  VolumeInfo,
  WGStatus,
  WGPeerCreate,
  WGPeerToggle,
  AppInfo,
  StoreApp,
  ScriptInfo,
  ScriptExecutionResult,
  DiscoveredService,
  SSHKey,
  SSHKeyAddRequest,
  SSHKeyDeleteRequest,
  SmartDeviceInfo,
  DebInstallResponse,
  AppVersion,
  UpgradeInfo,
  EnvConfigResponse,
  EnvConfigUpdateRequest,
  EnvConfigUpdateResponse,
  DiskIOResponse,
} from '../types/api'

const api = axios.create({ baseURL: '/api', withCredentials: true, timeout: 30000 })

// Endpoints that must never trigger a token refresh:
// - /auth/login: no session exists yet, a refresh attempt would always fail
//   and would bounce a user with stale cookies straight to /login.
// - /auth/mfa/verify: same — it runs before any session exists.
// - /auth/refresh: refreshing from inside a refresh would recurse.
// Every other endpoint — including GET /auth/me used by AuthContext on page
// load — MUST attempt a refresh first / on 401, otherwise any full page reload
// with an expired access cookie forces a new login even though the refresh
// cookie is still valid (the "logged out every morning" bug).
export function shouldAttemptRefresh(url: string | undefined): boolean {
  const path = (url || '').split('?')[0]
  return !(path === '/auth/login' || path === '/auth/refresh' || path === '/auth/mfa/verify'
    || path.startsWith('/auth/login/') || path.startsWith('/auth/refresh/'))
}

api.interceptors.request.use(async (config) => {
  const url = config.url || ''
  // Never refresh for the login screen itself: it has no session yet (or is
  // about to create one via /auth/login). Attempting one here just 401s and —
  // via the redirect below — reload-loops /login for every logged-out user.
  const onLoginPage = window.location.pathname.startsWith('/login')
  if (shouldAttemptRefresh(url) && !onLoginPage) {
    try {
      await ensureFreshToken()
    } catch {
      window.location.href = '/login'
      return Promise.reject(new Error('Session expired'))
    }
  }
  const csrfCookie = document.cookie.split('; ').find(row => row.startsWith('csrf_token='))
  if (csrfCookie && config.method && !['get', 'head', 'options'].includes(config.method)) {
    config.headers['X-CSRF-Token'] = csrfCookie.split('=')[1]
  }
  return config
})

let suppress401 = false
let refreshPromise: Promise<void> | null = null
// Epoch ms when the current access token expires. Tracked from the
// `expires_in` returned by login/refresh so we can refresh *before* it dies,
// keeping the session alive while the user is active (sliding session).
let accessTokenExpiresAt = 0
// Refresh this many ms before expiry — well within the access-token window so
// a single failed refresh can be retried without dropping the user.
const REFRESH_THRESHOLD_MS = 2 * 60 * 1000

async function doRefresh(): Promise<void> {
  if (!refreshPromise) {
    // /api/auth/refresh requires the CSRF header (same as every other
    // non-GET session endpoint). This raw fetch bypasses the axios
    // interceptor above, so attach the header here; logout goes through
    // `api` and is covered by the interceptor.
    const csrfCookie = document.cookie.split('; ').find(row => row.startsWith('csrf_token='))
    const headers: Record<string, string> = {}
    if (csrfCookie) {
      headers['X-CSRF-Token'] = csrfCookie.split('=')[1]
    }
    refreshPromise = fetch('/api/auth/refresh', { method: 'POST', credentials: 'include', headers })
      .then(async (resp) => {
        if (!resp.ok) throw new Error('Refresh failed')
        const body = await resp.json()
        if (body?.expires_in) {
          accessTokenExpiresAt = Date.now() + body.expires_in * 1000
        }
      })
      .finally(() => { refreshPromise = null })
  }
  return refreshPromise
}

// Test hook: the in-memory access-token expiry is module-private, which
// would make refresh behavior untestable (and leaves page-load re-anchoring
// to chance). Tests reset it via this symbol; production never calls it.
export const __resetTokenExpiryForTests = () => {
  accessTokenExpiresAt = 0
}

// Proactively refresh on activity when the access token is near expiry. This
// is what makes an active user never hit the 24h idle logout.
async function ensureFreshToken(): Promise<void> {
  // After a page load the in-memory expiry is unknown (0). Without re-anchoring
  // here, the first 401 would arrive exactly when the refresh token's idle
  // window dies too (both are login+24h under long access tokens) — a race we
  // always lose. One cheap rotation per page load fixes it.
  if (accessTokenExpiresAt === 0) {
    await doRefresh()
    return
  }
  if (Date.now() > accessTokenExpiresAt - REFRESH_THRESHOLD_MS) {
    await doRefresh()
  }
}

api.interceptors.response.use(
  (r) => r,
  async (error) => {
    const originalRequest = error.config
    const isRetry = originalRequest?._retry
    if (error.response?.status === 401 && !suppress401 && !isRetry && !window.location.pathname.startsWith('/login')) {
      if (!shouldAttemptRefresh(originalRequest.url)) {
        window.location.href = '/login'
        return Promise.reject(error)
      }
      originalRequest._retry = true
      try {
        await doRefresh()
        return api(originalRequest)
      } catch {
        window.location.href = '/login'
        return Promise.reject(error)
      }
    }
    return Promise.reject(error)
  },
)

export const login = (username: string, password: string) => {
  suppress401 = true
  return api.post<LoginResponse>('/auth/login', { username, password } as LoginRequest)
    .then((r) => {
      // Only an 'ok' response set session cookies. On 'mfa_required' the
      // expires_in is the pending-token TTL, so tracking it as an access-token
      // expiry would make the client think it was already signed in.
      if (r.data?.status !== 'mfa_required' && r.data?.expires_in) {
        accessTokenExpiresAt = Date.now() + r.data.expires_in * 1000
      }
      return r.data
    })
    .finally(() => { suppress401 = false })
}

// Completes the second step of a two-factor login. The mfa token is held by
// the caller in component state only — it must never reach localStorage.
export const verifyMfaLogin = (mfaToken: string, code: string) => {
  suppress401 = true
  return api.post<LoginResponse>('/auth/mfa/verify', { mfa_token: mfaToken, code })
    .then((r) => {
      if (r.data?.expires_in) {
        accessTokenExpiresAt = Date.now() + r.data.expires_in * 1000
      }
      return r.data
    })
    .finally(() => { suppress401 = false })
}

export const getMfaStatus = () => api.get<MfaStatusResponse>('/auth/mfa/status').then((r) => r.data)

export const startMfaSetup = () => api.post<MfaSetupResponse>('/auth/mfa/setup').then((r) => r.data)

export const activateMfa = (code: string) =>
  api.post<MfaActivateResponse>('/auth/mfa/activate', { code }).then((r) => r.data)

export const disableMfa = (password: string, code: string) =>
  api.post<{ status: string }>('/auth/mfa/disable', { password, code }).then((r) => r.data)

export const logout = () => api.post('/auth/logout').then((r) => {
  accessTokenExpiresAt = 0
  return r.data
})

export const getMe = () => api.get<{ username: string }>('/auth/me').then((r) => r.data)

export const getSystemStats = () => api.get<SystemStatsResponse>('/system/stats').then((r) => r.data)

export const getSystemInfo = () => api.get<SystemInfo>('/system/info').then((r) => r.data)

export const getDiskIO = () => api.get<DiskIOResponse>('/system/disk-io').then((r) => r.data)

export const getServices = () => api.get<ServiceInfo[]>('/services').then((r) => r.data)

export const controlService = (name: string, action: ServiceActionRequest['action']) => {
  // Backend waits up to 180s for `restart` (60s start / 30s stop). The global
  // 30s axios timeout would otherwise abort slow-but-successful restarts
  // client-side and surface a false "Failed to restart" error.
  const timeout = action === 'restart' ? 185000 : action === 'start' ? 65000 : 35000
  return api.post(`/services/${name}/control`, { action } as ServiceActionRequest, { timeout }).then((r) => r.data)
}

export const getProcesses = () => api.get<ProcessInfo[]>('/processes').then((r) => r.data)

export const killProcess = (pid: number, createTime?: number) =>
  api.post('/processes/kill', { pid, create_time: createTime } as ProcessKillRequest).then((r) => r.data)

export const getAptUpdates = () => api.get<AptUpdateStatus>('/apt/updates').then((r) => r.data)

export const runAptUpdate = () => api.post('/apt/update').then((r) => r.data)

export const runAptUpgrade = () => api.post('/apt/upgrade').then((r) => r.data)

export const getAptUpgradeStatus = () => api.get('/apt/upgrade/status').then((r) => r.data)

export const checkAptLock = () => api.get('/apt/lock').then((r) => r.data)

// Central helper for SSE/data streams (Gate 6a B19): EventSource cannot
// run axios interceptors, so every stream entry point MUST go through here
// to get a proactive token rotation before connecting. Without it a stream
// opened with an expired access cookie 401s immediately (EventSource has no
// retry-with-refresh path, unlike axios).
//
// 401 path, documented: if the stream itself later returns 401 (token expired
// mid-stream), EventSource auto-retries the connection WITHOUT refreshing —
// the next `ensureFreshToken()` call (any axios activity, or the page's own
// reconnect logic) rotates the cookie and the stream's retry then succeeds.
// Streams therefore stay alive across rotations with at most a reconnect gap.
export const streamWithAuth = async (
  url: string,
  init?: EventSourceInit,
): Promise<EventSource> => {
  await ensureFreshToken()
  return new EventSource(url, { withCredentials: true, ...init })
}

export const streamAptUpgrade = () => {
  return streamWithAuth('/api/apt/upgrade/stream')
}

export const streamAptUpgradeSelected = (packages: string[]) => {
  const pkgs = encodeURIComponent(packages.join(','))
  return streamWithAuth(`/api/apt/upgrade/selected/stream?packages=${pkgs}`)
}

export const streamLogs = (params: URLSearchParams) => {
  return streamWithAuth(`/api/logs/stream?${params.toString()}`)
}

export const streamDockerLogs = (name: string, params: URLSearchParams) => {
  return streamWithAuth(`/api/docker/containers/${encodeURIComponent(name)}/logs/stream?${params.toString()}`)
}

export const streamSystemStats = () => {
  return streamWithAuth('/api/system/stream')
}

export const shutdown = () => api.post('/power/shutdown').then((r) => r.data)

export const reboot = () => api.post('/power/reboot').then((r) => r.data)

export const getCronJobs = () => api.get<CronEntry[]>('/cron').then((r) => r.data)

export const createCronJob = (body: CronCreateRequest) => api.post('/cron', body).then((r) => r.data)

export const updateCronJob = (index: number, body: CronCreateRequest) => api.put(`/cron/${index}`, body).then((r) => r.data)

export const deleteCronJob = (index: number) => api.delete(`/cron/${index}`).then((r) => r.data)

export const toggleCronJob = (index: number, enabled: boolean) => api.patch(`/cron/${index}/toggle`, { enabled }).then((r) => r.data)

export const runCronJob = (index: number) =>
  api.post<CronRunResult>(`/cron/${index}/run`, null, { timeout: 70000 }).then((r) => r.data)

export const getStorage = () => api.get<StorageInfo>('/storage').then((r) => r.data)

export const getSmartInfo = () => api.get<SmartDeviceInfo[]>('/storage/smart').then((r) => r.data)

export const getUsersAndGroups = () => api.get<UsersAndGroups>('/users').then((r) => r.data)

export const createUser = (body: { username: string; password: string; shell?: string; home?: string; groups?: string[] }) =>
  api.post('/users/users', body).then((r) => r.data)

export const deleteUser = (username: string, removeHome = false) =>
  api.delete(`/users/users/${username}`, { params: { remove_home: removeHome } }).then((r) => r.data)

export const addSudo = (username: string) => api.post(`/users/users/${username}/sudo`).then((r) => r.data)

export const removeSudo = (username: string) => api.delete(`/users/users/${username}/sudo`).then((r) => r.data)

export const createGroup = (body: { name: string; gid?: number }) => api.post('/users/groups', body).then((r) => r.data)

export const deleteGroup = (name: string) => api.delete(`/users/groups/${name}`).then((r) => r.data)

export const getLogs = (params: { unit?: string; priority?: string; search?: string; lines?: number; boot?: string }) =>
  api.get<LogEntry[]>('/logs', { params }).then((r) => r.data)

export const getLogUnits = () => api.get<string[]>('/logs/units').then((r) => r.data)

export const getTimers = () => api.get<TimerInfo[]>('/timers').then((r) => r.data)

export const triggerTimer = (unit: string) => api.post(`/timers/${encodeURIComponent(unit)}/trigger`).then((r) => r.data)

export const enableTimer = (unit: string) => api.post(`/timers/${encodeURIComponent(unit)}/enable`).then((r) => r.data)

export const disableTimer = (unit: string) => api.post(`/timers/${encodeURIComponent(unit)}/disable`).then((r) => r.data)

export const getFirewall = () => api.get<FirewallResponse>('/firewall').then((r) => r.data)

export const enableFirewall = () => api.post('/firewall/enable').then((r) => r.data)

export const disableFirewall = () => api.post('/firewall/disable').then((r) => r.data)

export const createFirewallRule = (body: UFWRuleCreate) => api.post('/firewall/rules', body).then((r) => r.data)

export const deleteFirewallRule = (ruleNumber: number) => api.delete(`/firewall/rules/${ruleNumber}`).then((r) => r.data)

export const resetFirewall = () => api.post('/firewall/reset').then((r) => r.data)

export const getFiles = (path: string) => api.get<FileInfo[]>('/files', { params: { path } }).then((r) => r.data)

export const getFileContent = (path: string) => api.get<FileContent>('/files/content', { params: { path } }).then((r) => r.data)

export const saveFileContent = (body: FileContent) => api.post('/files/content', body).then((r) => r.data)

export const saveFileContentAsRoot = (body: FileContent) => api.post('/files/content/root', body).then((r) => r.data)

export const createFileOrDir = (body: FileCreate) => api.post('/files', body).then((r) => r.data)

export const renameFile = (body: FileRename) => api.put('/files/rename', body).then((r) => r.data)

export const deleteFile = (path: string) => api.delete('/files', { params: { path } }).then((r) => r.data)

export const changePermissions = (body: FilePermissions) => api.patch('/files/permissions', body).then((r) => r.data)

export const uploadFile = (path: string, file: File) => {
  const fd = new FormData()
  fd.append('file', file)
  // No explicit Content-Type: the browser sets multipart/form-data with the
  // correct boundary automatically (an explicit value drops the boundary).
  return api.post('/files/upload', fd, { params: { path } }).then((r) => r.data)
}

export const createArchive = (body: FileArchive) => api.post('/files/archive', body).then((r) => r.data)

export const extractArchive = (path: string, dest: string = '') => api.post('/files/extract', null, { params: { path, dest } }).then((r) => r.data)

export const downloadFile = (path: string) => `/api/files/download?path=${encodeURIComponent(path)}`
export const previewFile = (path: string) => `/api/files/preview?path=${encodeURIComponent(path)}`

// Multi-file ZIP download.
//
// The backend enforces the 50MB combined cap twice: once on this stat-only
// check (so an over-limit selection comes back as a normal error message the
// page can show) and again while building the archive, which is the request
// that actually reads the bytes. Both calls are stateless, so the download may
// be served by a different worker than the check — that is intentional.
export const checkZipDownload = (paths: string[]) =>
  api.post<FileZipCheck>('/files/zip/check', { paths } satisfies FileZip).then((r) => r.data)

export const downloadFilesZip = (paths: string[]) => {
  const query = paths.map((p) => `paths=${encodeURIComponent(p)}`).join('&')
  return `/api/files/download-zip?${query}`
}

export const getContainers = () => api.get<ContainerInfo[]>('/docker/containers').then((r) => r.data)

export const getContainerStats = () => api.get<ContainerStats[]>('/docker/containers/stats').then((r) => r.data)

export const controlContainer = (name: string, action: ContainerControlRequest['action']) =>
  api.post(`/docker/containers/${name}/control`, { action } as ContainerControlRequest).then((r) => r.data)

export const inspectContainer = (name: string) => api.get<ContainerInspect>(`/docker/containers/${name}/inspect`).then((r) => r.data)

export const getImages = () => api.get<ImageInfo[]>('/docker/images').then((r) => r.data)

export const pullImage = (body: ImagePullRequest) => api.post('/docker/images/pull', body).then((r) => r.data)

export const removeImage = (name: string) => api.delete(`/docker/images/${name}`).then((r) => r.data)

export const getNetworks = () => api.get<NetworkInfo[]>('/docker/networks').then((r) => r.data)

export const getVolumes = () => api.get<VolumeInfo[]>('/docker/volumes').then((r) => r.data)

export const getWGStatus = () => api.get<WGStatus>('/wireguard/status').then((r) => r.data)

export const wgControlService = (action: string) => api.post('/wireguard/service/control', null, { params: { action } }).then((r) => r.data)

export const getWGPeers = () => api.get('/wireguard/peers').then((r) => r.data)

export const createWGPeer = (body: WGPeerCreate) => api.post('/wireguard/peers', body).then((r) => r.data)

export const deleteWGPeer = (publicKey: string) => api.delete(`/wireguard/peers`, { params: { key: publicKey } }).then((r) => r.data)

export const toggleWGPeer = (publicKey: string, body: WGPeerToggle) => api.post(`/wireguard/peers/toggle`, { ...body, public_key: publicKey }).then((r) => r.data)

export const getWGPeerConfig = (publicKey: string) => api.get(`/wireguard/peers/config`, { params: { key: publicKey }, responseType: 'text' }).then((r) => r.data)

export const getWGPeerQR = (publicKey: string) => `/api/wireguard/peers/qr?key=${encodeURIComponent(publicKey)}`

export const getApps = () => api.get<AppInfo[]>('/apps').then((r) => r.data)

export const uninstallApp = (name: string) => api.post('/apps/uninstall', { name }).then((r) => r.data)

export const getStoreCatalog = () => api.get<StoreApp[]>('/store').then((r) => r.data)

export const installStoreApp = (id: string) => api.post('/store/install', { id }).then((r) => r.data)

export const getScripts = () => api.get<ScriptInfo[]>('/scripts').then((r) => r.data)

export const createScript = (body: { name: string; script: string }) => api.post<ScriptInfo>('/scripts', body).then((r) => r.data)

export const updateScript = (id: string, body: { name: string; script: string }) => api.put<ScriptInfo>(`/scripts/${id}`, body).then((r) => r.data)

export const deleteScript = (id: string) => api.delete(`/scripts/${id}`).then((r) => r.data)

export const executeScript = (id: string) => api.post<ScriptExecutionResult>(`/scripts/${id}/execute`).then((r) => r.data)

export const getHomepageServices = () => api.get<DiscoveredService[]>('/homepage/services').then((r) => r.data)

export const getSSHKeys = () => api.get<SSHKey[]>('/ssh/keys').then((r) => r.data)

export const addSSHKey = (body: SSHKeyAddRequest) => api.post('/ssh/keys', body).then((r) => r.data)

export const deleteSSHKey = (body: SSHKeyDeleteRequest) => api.delete('/ssh/keys', { data: body }).then((r) => r.data)

export const generateSSHKeyPair = () => api.post<{ status: string; private_key: string; message: string }>('/ssh/keys/generate').then((r) => r.data)

export const installDebFromUrl = (url: string) => {
  const fd = new FormData()
  fd.append('url', url)
  // No explicit Content-Type: the browser sets multipart/form-data with the
  // correct boundary automatically (an explicit value drops the boundary).
  return api.post<DebInstallResponse>('/deb/install', fd).then((r) => r.data)
}

export const installDebFromFile = (file: File) => {
  const fd = new FormData()
  fd.append('file', file)
  // No explicit Content-Type: the browser sets multipart/form-data with the
  // correct boundary automatically (an explicit value drops the boundary).
  return api.post<DebInstallResponse>('/deb/install', fd).then((r) => r.data)
}

export const checkDebLock = () => api.get<{ locked: boolean; processes: Array<{ pid: string; command: string }> }>('/deb/lock').then((r) => r.data)

export const getAppVersion = () => api.get<AppVersion>('/app/version').then((r) => r.data)

export const upgradeApp = () => api.post<UpgradeInfo>('/app/upgrade').then((r) => r.data)

export const getEnvConfig = () => api.get<EnvConfigResponse>('/settings/env').then((r) => r.data)

export const updateEnvConfig = (body: EnvConfigUpdateRequest) => api.put<EnvConfigUpdateResponse>('/settings/env', body).then((r) => r.data)

export { api }

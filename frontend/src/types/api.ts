export interface LoginRequest {
  username: string
  password: string
}

export interface LoginResponse {
  // 'mfa_required' means the password passed but no session was created;
  // mfa_token must be exchanged at /auth/mfa/verify to get the cookies.
  status: 'ok' | 'mfa_required'
  token_type: string
  expires_in: number
  mfa_token?: string
}

export interface MfaStatusResponse {
  enabled: boolean
  pending: boolean
  recovery_codes_left: number
  created_at: number | null
}

export interface MfaSetupResponse {
  secret: string
  provisioning_uri: string
  qr_svg: string
}

export interface MfaActivateResponse {
  enabled: boolean
  recovery_codes: string[]
}

export interface ServiceInfo {
  name: string
  description: string
  state: 'active' | 'inactive' | 'failed' | 'activating' | 'deactivating' | 'reloading' | 'maintenance'
  sub_state: string
}

export interface ServiceActionRequest {
  action: 'start' | 'stop' | 'restart'
}

export interface ProcessInfo {
  pid: number
  user: string
  cpu_percent: number
  memory_percent: number
  command: string
  create_time: number
}

export interface ProcessKillRequest {
  pid: number
  create_time?: number
}

export interface AptPackage {
  name: string
  current_version: string
  candidate_version: string
}

export interface AptUpdateStatus {
  update_available: number
  packages: AptPackage[]
}

export interface SystemStatsResponse {
  cpu_percent: number
  cpu_temp: number | null
  ram_total: number
  ram_used: number
  ram_percent: number
  swap_total: number
  swap_used: number
  swap_percent: number
  disk_total: number
  disk_used: number
  disk_percent: number
  uptime_seconds: number
}

export interface SystemInfo {
  hostname: string
  os_name: string
  os_version: string
  kernel: string
  arch: string
  cpu_model: string
  cpu_cores: number
  python_version: string
}

export interface CronEntry {
  index: number
  minute: string
  hour: string
  day: string
  month: string
  weekday: string
  command: string
  enabled: boolean
  comment: string
}

export interface CronCreateRequest {
  minute: string
  hour: string
  day: string
  month: string
  weekday: string
  command: string
  comment: string
}

export interface CronRunResult {
  command: string
  executed_as: string
  stdout: string
  stderr: string
  returncode: number
  duration_ms: number
}

export interface MountInfo {
  device: string
  mountpoint: string
  fstype: string
  opts: string
  total: number
  used: number
  free: number
  percent: number
  is_usb: boolean
}

export interface UsbDeviceInfo {
  name: string
  vendor: string
  product: string
  serial: string
}

export interface StorageInfo {
  mounts: MountInfo[]
  usb_devices: UsbDeviceInfo[]
}

export interface UserInfo {
  username: string
  uid: number
  gid: number
  home: string
  shell: string
  groups: string[]
  is_sudo: boolean
  last_login: string
}

export interface GroupInfo {
  name: string
  gid: number
  members: string[]
}

export interface UsersAndGroups {
  users: UserInfo[]
  groups: GroupInfo[]
}

export interface LogEntry {
  timestamp: string
  hostname: string
  unit: string
  priority: string
  message: string
}

export interface TimerInfo {
  unit: string
  description: string
  active: boolean
  triggered: boolean
  next_trigger: string
  last_trigger: string
}

export interface UFWStatus {
  enabled: boolean
  logging: string
  default_incoming: string
  default_outgoing: string
  default_routed: string
}

export interface UFWRule {
  to: string
  action: string
  from_: string
  port: string
  protocol: string
  number: number | null
}

export interface FirewallResponse {
  status: UFWStatus
  rules: UFWRule[]
}

export interface UFWRuleCreate {
  port: string
  protocol: string
  action: string
  from_: string
}

export interface SecurityIssue {
  id: string
  type: string
  severity: 'low' | 'medium' | 'high' | 'critical' | 'info'
  description: string
  details: string
}

export interface SecuritySummary {
  total_issues: number
  severity_counts: {
    critical: number
    high: number
    medium: number
    low: number
    info: number
  }
  status: 'pass' | 'warning' | 'fail'
}

export interface SecurityScanReport {
  issues: SecurityIssue[]
  summary: SecuritySummary
}

export interface FileInfo {
  name: string
  path: string
  is_dir: boolean
  is_file: boolean
  is_link: boolean
  size: number
  permissions: string
  octal: string
  owner: string
  group: string
  modified: number
  mime_type: string
}

export interface FileContent {
  path: string
  content: string
  encoding: string
  is_binary: boolean
}

export interface FileRename {
  old_path: string
  new_name: string
}

export interface FileCreate {
  path: string
  is_dir: boolean
}

export interface FilePermissions {
  path: string
  mode: string
}

export interface FileArchive {
  paths: string[]
  archive_path: string
  format: string
}

export interface FileZip {
  paths: string[]
}

/** Result of the stat-only pre-check before a multi-file ZIP download. */
export interface FileZipCheck {
  file_count: number
  dir_count: number
  total_size: number
  max_size: number
}

export interface ContainerInfo {
  id: string
  name: string
  image: string
  state: string
  status: string
  created: string
  ports: string
}

export interface ContainerStats {
  id: string
  name: string
  cpu_percent: string
  memory_usage: string
  memory_percent: string
  net_io: string
  block_io: string
  pids: string
}

export interface ContainerInspect {
  id: string
  name: string
  image: string
  state: Record<string, unknown>
  config: Record<string, unknown>
  network_settings: Record<string, unknown>
  mounts: Record<string, unknown>[]
}

export interface ContainerControlRequest {
  action: 'start' | 'stop' | 'restart' | 'pause' | 'unpause'
}

export interface ImageInfo {
  id: string
  repository: string
  tag: string
  size: string
  created: string
}

export interface ImagePullRequest {
  image: string
  tag: string
}

export interface NetworkInfo {
  id: string
  name: string
  driver: string
  scope: string
  internal: boolean
}

export interface VolumeInfo {
  name: string
  driver: string
  mountpoint: string
  scope: string
}

export interface WGPeer {
  name: string
  public_key: string
  allowed_ips: string
  enabled: boolean
  connected?: boolean
  endpoint?: string
  latest_handshake?: string
  transfer_rx?: number
  transfer_tx?: number
  persistent_keepalive?: string | number
}

export interface WGStatus {
  active: boolean
  address: string
  port: number
  dns: string
  endpoint: string
  public_key: string
  peers: WGPeer[]
}

export interface WGPeerCreate {
  name: string
  allowed_ips: string
  endpoint: string
  persistent_keepalive: number
  generate_keypair: boolean
  private_key: string
  public_key: string
  dns: string
  client_endpoint: string
}

export interface WGPeerToggle {
  enabled: boolean
}

export interface AptUpgradeEvent {
  line?: string
  current?: number
  total?: number
  done?: boolean
  returncode?: number
  error?: string
}

export interface AptLockStatus {
  locked: boolean
  processes: Array<{ pid: string; command: string }>
}

export interface AptUpgradeStatus {
  running: boolean
  started_at?: number
  finished_at?: number
  returncode?: number
  total?: number
  lock_held?: boolean
  processes?: Array<{ pid: string; command: string }>
}

export interface AppInfo {
  name: string
  version: string
  description: string
  size_bytes: number
  source: 'manual' | 'dependency'
}

export interface StoreApp {
  id: string
  name: string
  category: string
  description: string
  packages: string[]
  icon: string
  installed: boolean
}

export interface DebInstallRequest {
  url: string | null
}

export interface DebInstallResponse {
  status: string
  message: string
  package_name: string | null
}

export interface ScriptInfo {
  id: string
  name: string
  script: string
  created_at: string
  updated_at: string
}

export interface ScriptExecutionResult {
  stdout: string
  stderr: string
  returncode: number
  duration_ms: number
}

export interface DiscoveredService {
  port: number
  name: string
  icon: string
  color: string
  url: string
  process: string
  is_loopback: boolean
  is_known: boolean
}

export interface SSHKey {
  type: string
  key: string
  comment: string
  full_string: string
}

export interface SSHKeyAddRequest {
  public_key: string
}

export interface SSHKeyDeleteRequest {
  key_string: string
}

export interface SmartAttribute {
  id: number
  name: string
  value: number
  worst: number
  thresh: number
  raw_string: string
  failed: boolean
}

export interface SmartDeviceInfo {
  name: string
  model: string
  serial: string
  firmware: string
  capacity_bytes: number
  smart_status: string | null
  temperature_c: number | null
  power_on_hours: number | null
  attributes: SmartAttribute[]
  error_message: string | null
  device_type: string
  lifetime_typical: string | null
  lifetime_best: string | null
  pre_eol_info: string | null
  raid_level: string | null
  raid_disks: number | null
  degraded: number | null
  sync_action: string | null
  sync_progress: number | null
  array_state: string | null
  md_components: string[]
}

export interface DiskIOInfo {
  device: string
  read_bytes: number
  write_bytes: number
  read_count: number
  write_count: number
  read_time_ms: number
  write_time_ms: number
  busy_time_ms: number
}

export interface DiskIOResponse {
  devices: DiskIOInfo[]
  total_read_bytes: number
  total_write_bytes: number
}

export interface AppVersion {
  current: string
  latest: string | null
  update_available: boolean
  release_notes: string
  release_date: string
}

export interface UpgradeInfo {
  status: 'ok' | 'updating' | 'error'
  message: string
  current_version: string
  new_version: string | null
}

export interface EnvConfigField {
  key: string
  label: string
  description: string
  field_type: 'string' | 'integer' | 'boolean' | 'comma_list' | 'secret'
  sensitive: boolean
  restart_required: boolean
  placeholder: string
  validation_hint: string
}

export interface EnvConfigResponse {
  fields: EnvConfigField[]
  values: Record<string, string>
  env_path: string
  restart_required_note: string
}

export interface EnvConfigUpdateRequest {
  jwt_secret?: string
  jwt_algorithm?: string
  access_token_minutes?: number
  allowed_origin?: string
  browse_root?: string
  admin_users?: string
  cookie_secure?: boolean
  refresh_idle_hours?: number
  refresh_absolute_days?: number
}

export interface EnvConfigUpdateResponse {
  status: string
  message: string
  changed_keys: string[]
  restart_required: boolean
  warnings: string[]
}

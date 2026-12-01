from pydantic import BaseModel, Field
from typing import Literal
from os import environ
from pathlib import Path
import re


class LoginRequest(BaseModel):
    username: str
    password: str


class LoginResponse(BaseModel):
    # "ok" means the session cookies were set. "mfa_required" means the password
    # checked out but no session exists yet: mfa_token must be exchanged at
    # /auth/mfa/verify, which is what sets the cookies.
    status: Literal["ok", "mfa_required"] = "ok"
    token_type: str = "bearer"
    expires_in: int
    mfa_token: str | None = None


class MfaVerifyRequest(BaseModel):
    mfa_token: str
    code: str = Field(min_length=4, max_length=16)


class MfaStatusResponse(BaseModel):
    enabled: bool
    pending: bool
    recovery_codes_left: int
    created_at: float | None = None


class MfaSetupResponse(BaseModel):
    secret: str
    provisioning_uri: str
    qr_svg: str


class MfaActivateRequest(BaseModel):
    code: str = Field(min_length=4, max_length=16)


class MfaActivateResponse(BaseModel):
    enabled: bool
    recovery_codes: list[str] = []


class MfaDisableRequest(BaseModel):
    password: str
    code: str = Field(min_length=4, max_length=16)


class RefreshTokenRequest(BaseModel):
    refresh_token: str


class RefreshResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class SystemStatsResponse(BaseModel):
    cpu_percent: float
    cpu_temp: float | None = None
    ram_total: int
    ram_used: int
    ram_percent: float
    swap_total: int
    swap_used: int
    swap_percent: float
    disk_total: int
    disk_used: int
    disk_percent: float
    uptime_seconds: float = 0


class SystemInfo(BaseModel):
    hostname: str
    os_name: str
    os_version: str
    kernel: str
    arch: str
    cpu_model: str
    cpu_cores: int
    python_version: str


class ServiceInfo(BaseModel):
    name: str
    description: str
    state: Literal["active", "inactive", "failed", "activating", "deactivating", "reloading", "maintenance"]
    sub_state: str


class ServiceActionRequest(BaseModel):
    action: Literal["start", "stop", "restart"]


class ProcessInfo(BaseModel):
    pid: int
    user: str
    cpu_percent: float
    memory_percent: float
    command: str
    create_time: float = 0.0


class ProcessKillRequest(BaseModel):
    pid: int
    create_time: float = 0.0


class AptPackage(BaseModel):
    name: str
    current_version: str
    candidate_version: str


class AptUpdateStatus(BaseModel):
    update_available: int
    packages: list[AptPackage]


class CronEntry(BaseModel):
    index: int
    minute: str
    hour: str
    day: str
    month: str
    weekday: str
    command: str
    enabled: bool = True
    comment: str = ""


class CronCreateRequest(BaseModel):
    minute: str = "*"
    hour: str = "*"
    day: str = "*"
    month: str = "*"
    weekday: str = "*"
    command: str
    comment: str = ""


class CronUpdateRequest(BaseModel):
    minute: str = "*"
    hour: str = "*"
    day: str = "*"
    month: str = "*"
    weekday: str = "*"
    command: str
    comment: str = ""


class CronToggleRequest(BaseModel):
    enabled: bool


class CronRunResult(BaseModel):
    command: str
    executed_as: str
    stdout: str
    stderr: str
    returncode: int
    duration_ms: float


class MountInfo(BaseModel):
    device: str
    mountpoint: str
    fstype: str
    opts: str
    total: int = 0
    used: int = 0
    free: int = 0
    percent: float = 0.0
    is_usb: bool = False


class UsbDeviceInfo(BaseModel):
    name: str
    vendor: str
    product: str
    serial: str = ""


class StorageInfo(BaseModel):
    mounts: list[MountInfo]
    usb_devices: list[UsbDeviceInfo]


class UserInfo(BaseModel):
    username: str
    uid: int
    gid: int
    home: str
    shell: str
    groups: list[str]
    is_sudo: bool = False
    last_login: str = ""


class GroupInfo(BaseModel):
    name: str
    gid: int
    members: list[str]


class UserCreateRequest(BaseModel):
    username: str
    password: str
    uid: int | None = None
    shell: str = "/bin/bash"
    home: str | None = None
    groups: list[str] = []


class UserUpdateRequest(BaseModel):
    shell: str | None = None
    home: str | None = None
    groups: list[str] = []
    password: str | None = None


class GroupCreateRequest(BaseModel):
    name: str
    gid: int | None = None


class UsersAndGroups(BaseModel):
    users: list[UserInfo]
    groups: list[GroupInfo]


class LogEntry(BaseModel):
    timestamp: str
    hostname: str
    unit: str
    priority: str
    message: str


class LogQuery(BaseModel):
    unit: str = ""
    priority: str = ""
    search: str = ""
    lines: int = 100
    boot: str = ""


class UFWStatus(BaseModel):
    enabled: bool
    logging: str
    default_incoming: str
    default_outgoing: str
    default_routed: str


class UFWRule(BaseModel):
    to: str
    action: str
    from_: str = "ANYWHERE"
    port: str = ""
    protocol: str = ""
    number: int | None = None


class UFWRuleCreate(BaseModel):
    port: str
    protocol: str = "any"
    action: str = "allow"
    from_: str = "any"


class UFWRuleDelete(BaseModel):
    rule_number: int


class TimerInfo(BaseModel):
    unit: str
    description: str
    active: bool
    triggered: bool
    next_trigger: str
    last_trigger: str


class FileInfo(BaseModel):
    name: str
    path: str
    is_dir: bool
    is_file: bool
    is_link: bool
    size: int = 0
    permissions: str = ""
    octal: str = ""
    owner: str = ""
    group: str = ""
    modified: float = 0
    mime_type: str = ""


class FileContent(BaseModel):
    path: str
    content: str
    encoding: str = "utf-8"
    is_binary: bool = False


class FileRename(BaseModel):
    old_path: str
    new_name: str


class FileCreate(BaseModel):
    path: str
    is_dir: bool = False


class FilePermissions(BaseModel):
    path: str
    mode: str


class FileArchive(BaseModel):
    paths: list[str]
    archive_path: str
    format: Literal["zip", "gztar", "bztar", "xztar", "tar"] = "zip"


class FileZip(BaseModel):
    paths: list[str]


class WGServerConfig(BaseModel):
    address: str
    listen_port: int
    public_key: str
    private_key: str = ""
    post_up: str = ""
    post_down: str = ""
    peers: list[dict]


class WGPeerInfo(BaseModel):
    public_key: str
    allowed_ips: str
    endpoint: str = ""
    name: str = ""
    enabled: bool = True
    latest_handshake: str = ""
    transfer_rx: int = 0
    transfer_tx: int = 0
    persistent_keepalive: int = 0


class WGPeerCreate(BaseModel):
    name: str = ""
    allowed_ips: str = ""
    endpoint: str = ""
    persistent_keepalive: int = 0
    generate_keypair: bool = True
    private_key: str = ""
    public_key: str = ""
    dns: str = ""
    client_endpoint: str = ""


class WGPeerToggle(BaseModel):
    public_key: str
    enabled: bool


class WGServerUpdate(BaseModel):
    listen_port: int | None = None
    address: str | None = None
    dns: str | None = None
    client_endpoint: str | None = None


class ContainerInfo(BaseModel):
    id: str
    name: str
    image: str
    state: str
    status: str
    created: str
    ports: str = ""


class ContainerStats(BaseModel):
    id: str
    name: str
    cpu_percent: str
    memory_usage: str
    memory_percent: str
    net_io: str
    block_io: str
    pids: str


class ContainerInspect(BaseModel):
    id: str
    name: str
    image: str
    state: dict
    config: dict
    network_settings: dict
    mounts: list[dict]


class ContainerLogQuery(BaseModel):
    container_id: str
    lines: int = 100
    follow: bool = False


class ContainerControlRequest(BaseModel):
    action: Literal["start", "stop", "restart", "pause", "unpause"]


class ImageInfo(BaseModel):
    id: str
    repository: str
    tag: str
    size: str
    created: str


class ImagePullRequest(BaseModel):
    image: str
    tag: str = "latest"


class NetworkInfo(BaseModel):
    id: str
    name: str
    driver: str
    scope: str
    internal: bool


class VolumeInfo(BaseModel):
    name: str
    driver: str
    mountpoint: str
    scope: str


class AppInfo(BaseModel):
    name: str
    version: str
    description: str
    size_bytes: int = 0
    source: Literal["manual", "dependency"] = "manual"


class AppUninstallRequest(BaseModel):
    name: str


class DebInstallRequest(BaseModel):
    url: str | None = None


class DebInstallResponse(BaseModel):
    status: str
    message: str
    package_name: str | None = None


class ScriptInfo(BaseModel):
    id: str
    name: str
    script: str
    created_at: str
    updated_at: str


class ScriptCreate(BaseModel):
    name: str
    script: str


class ScriptUpdate(BaseModel):
    name: str
    script: str


class ScriptExecutionResult(BaseModel):
    stdout: str
    stderr: str
    returncode: int
    duration_ms: float


class DiscoveredService(BaseModel):
    port: int
    name: str
    icon: str
    color: str
    url: str
    process: str
    is_loopback: bool
    is_known: bool


class SSHKey(BaseModel):
    type: str
    key: str
    comment: str
    full_string: str


class SSHKeyAddRequest(BaseModel):
    public_key: str


class SSHKeyDeleteRequest(BaseModel):
    key_string: str


class SmartAttribute(BaseModel):
    id: int
    name: str
    value: int
    worst: int
    thresh: int
    raw_string: str
    failed: bool


class SmartDeviceInfo(BaseModel):
    name: str
    model: str
    serial: str
    firmware: str
    capacity_bytes: int
    smart_status: str | None = None
    temperature_c: int | None = None
    power_on_hours: int | None = None
    attributes: list[SmartAttribute]
    error_message: str | None = None
    device_type: str = "ata"
    lifetime_typical: str | None = None
    lifetime_best: str | None = None
    pre_eol_info: str | None = None
    raid_level: str | None = None
    raid_disks: int | None = None
    degraded: int | None = None
    sync_action: str | None = None
    sync_progress: float | None = None
    array_state: str | None = None
    md_components: list[str] = []


class DiskIOInfo(BaseModel):
    device: str
    read_bytes: int
    write_bytes: int
    read_count: int
    write_count: int
    read_time_ms: int
    write_time_ms: int
    busy_time_ms: int = 0


class DiskIOResponse(BaseModel):
    devices: list[DiskIOInfo]
    total_read_bytes: int
    total_write_bytes: int


class SecurityIssue(BaseModel):
    id: str
    type: str
    severity: Literal["low", "medium", "high", "critical", "info"]
    description: str
    details: str = ""


class SecurityScanReport(BaseModel):
    issues: list[SecurityIssue]
    summary: dict


class AppVersion(BaseModel):
    current: str
    latest: str | None = None
    update_available: bool = False
    release_notes: str = ""
    release_date: str = ""


class UpgradeInfo(BaseModel):
    status: Literal["ok", "updating", "error"]
    message: str
    current_version: str
    new_version: str | None = None


class EnvConfigField(BaseModel):
    key: str
    label: str
    description: str
    field_type: Literal["string", "integer", "boolean", "comma_list", "secret"]
    sensitive: bool = False
    restart_required: bool = True
    placeholder: str = ""
    validation_hint: str = ""


class EnvConfigResponse(BaseModel):
    fields: list[EnvConfigField]
    values: dict[str, str]
    env_path: str
    restart_required_note: str = "Changes require a service restart to take effect."


class EnvConfigUpdateRequest(BaseModel):
    jwt_secret: str | None = None
    jwt_algorithm: str | None = None
    access_token_minutes: int | None = None
    allowed_origin: str | None = None
    browse_root: str | None = None
    admin_users: str | None = None
    cookie_secure: bool | None = None
    refresh_idle_hours: int | None = None
    refresh_absolute_days: int | None = None


class EnvConfigUpdateResponse(BaseModel):
    status: str
    message: str
    changed_keys: list[str]
    restart_required: bool
    warnings: list[str] = []


class Settings:
    def __init__(self):
        self.jwt_secret_key = environ.get("SYSTEMHELM_JWT_SECRET", "dev-secret-change-me")
        self.jwt_algorithm = environ.get("SYSTEMHELM_JWT_ALGORITHM", "HS256")
        self.jwt_expire_minutes = int(environ.get("SYSTEMHELM_ACCESS_TOKEN_MINUTES", "30"))
        self.jwt_issuer = "systemhelm"
        self.jwt_audience = "systemhelm-api"
        self.allowed_origin = environ.get("SYSTEMHELM_ALLOWED_ORIGIN", "")
        self.app_name = "SystemHelm"
        browse_root = environ.get("SYSTEMHELM_BROWSE_ROOT", "")
        if not browse_root and environ.get("SYSTEMHELM_ENV", "") != "test":
            raise RuntimeError(
                "SYSTEMHELM_BROWSE_ROOT must be set explicitly. "
                "There is no safe default. Set it to e.g. /home or /srv. "
                "Setting it to / is supported but strongly discouraged."
            )
        self.file_browse_root = browse_root or "/"
        self.admin_users = [
            u.strip() for u in environ.get("SYSTEMHELM_ADMIN_USERS", "").split(",") if u.strip()
        ]
        self.cookie_secure = environ.get("SYSTEMHELM_COOKIE_SECURE", "false").lower() in ("1", "true", "yes")
        self.refresh_idle_hours = int(environ.get("SYSTEMHELM_REFRESH_IDLE_HOURS", "720"))
        self.refresh_absolute_days = int(environ.get("SYSTEMHELM_REFRESH_ABSOLUTE_DAYS", "30"))
        self.install_dir = environ.get("SYSTEMHELM_INSTALL_DIR", "/opt/systemhelm")
        self.repo_url = environ.get("SYSTEMHELM_REPO_URL", "https://github.com/mubaid/systemhelm")
        self._version: str | None = None

    def refresh_admin_users(self):
        """Re-read admin users from environment (updated by settings API at runtime)."""
        self.admin_users = [
            u.strip() for u in environ.get("SYSTEMHELM_ADMIN_USERS", "").split(",") if u.strip()
        ]

    @property
    def app_version(self) -> str:
        if self._version:
            return self._version
        version_file = Path(self.install_dir) / ".version"
        if version_file.exists():
            try:
                self._version = version_file.read_text().strip()
                return self._version
            except Exception:
                pass
        pyproject_file = Path(self.install_dir) / "pyproject.toml"
        if pyproject_file.exists():
            try:
                content = pyproject_file.read_text()
                match = re.search(r'version\s*=\s*"([^"]+)"', content)
                if match:
                    self._version = match.group(1)
                    return self._version
            except Exception:
                pass
        return "1.0.0"


settings = Settings()

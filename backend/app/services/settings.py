import os
import re
from pathlib import Path
from backend.app.schemas import settings, EnvConfigField, EnvConfigUpdateRequest

MANAGED_KEYS = {
    "SYSTEMHELM_JWT_SECRET": EnvConfigField(
        key="SYSTEMHELM_JWT_SECRET",
        label="JWT Secret",
        description="Secret key for signing JWT tokens. Leave blank to keep current value.",
        field_type="secret",
        sensitive=True,
        placeholder="Enter a new secret (min 16 characters)",
    ),
    "SYSTEMHELM_JWT_ALGORITHM": EnvConfigField(
        key="SYSTEMHELM_JWT_ALGORITHM",
        label="JWT Algorithm",
        description="Algorithm used for JWT signing.",
        field_type="string",
        placeholder="HS256",
    ),
    "SYSTEMHELM_ACCESS_TOKEN_MINUTES": EnvConfigField(
        key="SYSTEMHELM_ACCESS_TOKEN_MINUTES",
        label="Token Expiry (minutes)",
        description="How long access tokens remain valid.",
        field_type="integer",
        placeholder="30",
    ),
    "SYSTEMHELM_ALLOWED_ORIGIN": EnvConfigField(
        key="SYSTEMHELM_ALLOWED_ORIGIN",
        label="Allowed Origin (CORS)",
        description="Frontend URL allowed to make cross-origin requests.",
        field_type="string",
        placeholder="http://localhost:5173",
        validation_hint="Must start with http:// or https://",
    ),
    "SYSTEMHELM_BROWSE_ROOT": EnvConfigField(
        key="SYSTEMHELM_BROWSE_ROOT",
        label="File Browse Root",
        description="Root directory the file manager can access.",
        field_type="string",
        placeholder="/home",
        validation_hint="Must be an absolute path. Setting to / is discouraged.",
    ),
    "SYSTEMHELM_ADMIN_USERS": EnvConfigField(
        key="SYSTEMHELM_ADMIN_USERS",
        label="Admin Users",
        description="Comma-separated list of usernames with admin privileges.",
        field_type="comma_list",
        placeholder="root",
    ),
    "SYSTEMHELM_COOKIE_SECURE": EnvConfigField(
        key="SYSTEMHELM_COOKIE_SECURE",
        label="Cookie Secure Flag",
        description="Set cookies as Secure (requires HTTPS).",
        field_type="boolean",
    ),
    "SYSTEMHELM_REFRESH_IDLE_HOURS": EnvConfigField(
        key="SYSTEMHELM_REFRESH_IDLE_HOURS",
        label="Session Idle Timeout (hours)",
        description="Log out after this many hours of inactivity. Sliding window: resets on each refresh while active. Set to 720 (30 days) to stay logged in for up to 30 days.",
        field_type="integer",
        placeholder="720",
        validation_hint="1 - 8760 hours. Capped by the absolute ceiling below.",
    ),
    "SYSTEMHELM_REFRESH_ABSOLUTE_DAYS": EnvConfigField(
        key="SYSTEMHELM_REFRESH_ABSOLUTE_DAYS",
        label="Session Absolute Limit (days)",
        description="Hard ceiling: force re-authentication after this many days no matter how active (security cap).",
        field_type="integer",
        placeholder="30",
        validation_hint="1 - 365 days.",
    ),
}

VALUE_MAP = {
    "SYSTEMHELM_JWT_SECRET": "jwt_secret_key",
    "SYSTEMHELM_JWT_ALGORITHM": "jwt_algorithm",
    "SYSTEMHELM_ACCESS_TOKEN_MINUTES": "jwt_expire_minutes",
    "SYSTEMHELM_ALLOWED_ORIGIN": "allowed_origin",
    "SYSTEMHELM_BROWSE_ROOT": "file_browse_root",
    "SYSTEMHELM_ADMIN_USERS": "admin_users",
    "SYSTEMHELM_COOKIE_SECURE": "cookie_secure",
    "SYSTEMHELM_REFRESH_IDLE_HOURS": "refresh_idle_hours",
    "SYSTEMHELM_REFRESH_ABSOLUTE_DAYS": "refresh_absolute_days",
}

KEY_PREFIX = "SYSTEMHELM_"

# API request field name -> env var. Kept separate from VALUE_MAP (which maps
# env var -> Settings attribute) so the REST contract stays stable even though
# Settings uses different attribute names (jwt_secret_key, jwt_expire_minutes,
# file_browse_root).
REQUEST_TO_ENV = {
    "jwt_secret": "SYSTEMHELM_JWT_SECRET",
    "jwt_algorithm": "SYSTEMHELM_JWT_ALGORITHM",
    "access_token_minutes": "SYSTEMHELM_ACCESS_TOKEN_MINUTES",
    "allowed_origin": "SYSTEMHELM_ALLOWED_ORIGIN",
    "browse_root": "SYSTEMHELM_BROWSE_ROOT",
    "admin_users": "SYSTEMHELM_ADMIN_USERS",
    "cookie_secure": "SYSTEMHELM_COOKIE_SECURE",
    "refresh_idle_hours": "SYSTEMHELM_REFRESH_IDLE_HOURS",
    "refresh_absolute_days": "SYSTEMHELM_REFRESH_ABSOLUTE_DAYS",
}


def _resolve_env_path() -> Path:
    if os.environ.get("SYSTEMHELM_ENV") == "test":
        return Path("/tmp/.systemhelm-test-env")
    candidate = Path(settings.install_dir) / ".env"
    if candidate.exists():
        return candidate
    project_root = Path(__file__).resolve().parents[3] / ".env"
    if project_root.exists():
        return project_root
    return candidate


def _parse_env_file(path: Path) -> dict[str, str]:
    result = {}
    if not path.exists():
        return result
    for line in path.read_text().splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)", stripped)
        if match:
            key, value = match.group(1), match.group(2).strip()
            if len(value) >= 2 and value.startswith('"') and value.endswith('"'):
                # Double-quoted: written by _format_env_value, which escapes
                # embedded backslashes/quotes — unescape those two only so a
                # literal backslash before any other char survives.
                value = value[1:-1].replace('\\"', '"').replace("\\\\", "\\")
            elif len(value) >= 2 and value.startswith("'") and value.endswith("'"):
                value = value[1:-1]
            result[key] = value
    return result


def _get_current_value(key: str) -> str:
    attr = VALUE_MAP.get(key)
    if not attr:
        return ""
    val = getattr(settings, attr, "")
    if key == "SYSTEMHELM_ADMIN_USERS":
        return ",".join(val) if isinstance(val, list) else val
    if key == "SYSTEMHELM_COOKIE_SECURE":
        return "true" if val else "false"
    return str(val) if val is not None else ""


def _validate_field(key: str, value: str | None) -> str | None:
    if value is None:
        return None
    if key == "SYSTEMHELM_JWT_SECRET":
        if value and len(value) < 16:
            return "JWT secret must be at least 16 characters"
        return None
    if key == "SYSTEMHELM_ACCESS_TOKEN_MINUTES":
        try:
            n = int(value)
            if n < 1:
                return "Token expiry must be at least 1 minute"
            return None
        except ValueError:
            return "Must be a positive integer"
    if key == "SYSTEMHELM_ALLOWED_ORIGIN":
        if value and not value.startswith(("http://", "https://")):
            return "Must start with http:// or https://"
        return None
    if key == "SYSTEMHELM_BROWSE_ROOT":
        if value and not value.startswith("/"):
            return "Must be an absolute path"
        if value and not os.path.isdir(value):
            return "Directory does not exist"
        return None
    if key == "SYSTEMHELM_ADMIN_USERS":
        return None
    if key == "SYSTEMHELM_JWT_ALGORITHM":
        if value and value not in ("HS256", "HS384", "HS512"):
            return "Unsupported algorithm"
        return None
    if key == "SYSTEMHELM_COOKIE_SECURE":
        return None
    if key == "SYSTEMHELM_REFRESH_IDLE_HOURS":
        try:
            n = int(value)
            if n < 1 or n > 8760:
                return "Must be between 1 and 8760 hours (up to 365 days)"
            return None
        except ValueError:
            return "Must be a positive integer"
    if key == "SYSTEMHELM_REFRESH_ABSOLUTE_DAYS":
        try:
            n = int(value)
            if n < 1 or n > 365:
                return "Must be between 1 and 365 days"
            return None
        except ValueError:
            return "Must be a positive integer"
    return None


def _format_env_value(value: str) -> str:
    if '"' in value or "\\" in value:
        # Wrap and escape so _parse_env_file restores the exact value
        # (round-trip): backslashes first, then double quotes.
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if " " in value or "#" in value:
        return f'"{value}"'
    return value


def _write_env_file(path: Path, updates: dict[str, str]):
    for key, val in updates.items():
        str_val = str(val)
        if "\n" in str_val or "\r" in str_val:
            label = MANAGED_KEYS[key].label if key in MANAGED_KEYS else key
            raise ValueError(f"{label}: Value must not contain newline characters")
    lines = []
    seen_keys = set()
    managed_block = []

    if path.exists():
        raw = path.read_text()
        if raw:
            lines = raw.splitlines()

    updated_lines = []
    for line in lines:
        stripped = line.strip()
        match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)", stripped)
        if match and match.group(1) in updates:
            key = match.group(1)
            new_val = _format_env_value(updates[key])
            indent = line[: len(line) - len(line.lstrip())]
            if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", stripped):
                updated_lines.append(f"{indent}{key}={new_val}")
            else:
                updated_lines.append(f"{indent}{key}=\"{new_val}\"")
            seen_keys.add(key)
        else:
            updated_lines.append(line)

    for key, val in updates.items():
        if key not in seen_keys:
            managed_block.append(f"{key}={_format_env_value(val)}")

    if managed_block:
        updated_lines.append("")
        updated_lines.append("# SystemHelm managed settings")
        updated_lines.extend(managed_block)

    path.write_text("\n".join(updated_lines) + "\n")


def get_env_config() -> dict:
    env_path = _resolve_env_path()
    raw_values = _parse_env_file(env_path)
    fields = []
    values = {}
    for key in MANAGED_KEYS:
        field = MANAGED_KEYS[key]
        fields.append(field)
        current = _get_current_value(key)
        if field.sensitive:
            values[key] = ""
        else:
            values[key] = raw_values.get(key, current)
    return {
        "fields": [f.model_dump() for f in fields],
        "values": values,
        "env_path": str(env_path),
    }


def update_env_config(body: EnvConfigUpdateRequest) -> dict:
    env_path = _resolve_env_path()
    updates = {}
    warnings = []
    changed_keys = []

    payload = body.model_dump(exclude_unset=True)
    for py_key, value in payload.items():
        env_key = REQUEST_TO_ENV.get(py_key)
        if not env_key:
            continue
        if value is None:
            continue
        str_value = str(value) if not isinstance(value, bool) else ("true" if value else "false")
        error = _validate_field(env_key, str_value)
        if error:
            raise ValueError(f"{MANAGED_KEYS[env_key].label}: {error}")
        if env_key == "SYSTEMHELM_JWT_SECRET":
            if not str_value:
                continue
        existing = _get_current_value(env_key)
        if str_value != existing:
            updates[env_key] = str_value
            changed_keys.append(env_key)

    if not updates:
        return {
            "status": "ok",
            "message": "No changes detected.",
            "changed_keys": [],
            "restart_required": False,
            "warnings": [],
        }

    _write_env_file(env_path, updates)

    if "SYSTEMHELM_ADMIN_USERS" in changed_keys:
        warnings.append(
            "Changing admin users will take effect after restart. "
            "Removing yourself from the list will revoke admin access."
        )
    if "SYSTEMHELM_JWT_SECRET" in changed_keys:
        warnings.append(
            "Changing the JWT secret will invalidate all existing sessions after restart."
        )
    if "SYSTEMHELM_COOKIE_SECURE" in changed_keys:
        warnings.append(
            "Enabling cookie secure requires HTTPS. Access will break if the site is HTTP-only."
        )
    if "SYSTEMHELM_ALLOWED_ORIGIN" in changed_keys:
        warnings.append(
            "Changing the allowed origin may break frontend access if the URL is incorrect."
        )

    return {
        "status": "ok",
        "message": f"Configuration saved. {len(changed_keys)} setting(s) updated. Restart SystemHelm for changes to take effect.",
        "changed_keys": changed_keys,
        "restart_required": True,
        "warnings": warnings,
    }

import os
import time

DISABLE_FLAG = "/etc/systemhelm/disabled"
_DISABLE_CACHE_TTL = 1.0
_disable_cache: tuple[float, bool] | None = None

EXECUTABLE_EXTENSIONS = {
    ".sh", ".bash", ".py", ".pl", ".rb", ".php", ".cgi", ".exe", ".bin", ".elf",
    ".so", ".ko", ".cmd", ".bat", ".ps1", ".vbs", ".js", ".wsf",
}

BLOCKED_MIMES = {"image/svg+xml", "text/html", "application/xhtml+xml"}

UPLOAD_ALLOWED_EXTENSIONS = {
    ".txt", ".md", ".json", ".xml", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf",
    ".log", ".csv", ".tsv", ".sql", ".env", ".properties",
    ".css", ".scss", ".less", ".sass",
    ".js", ".ts", ".jsx", ".tsx", ".vue", ".svelte",
    ".py", ".rb", ".go", ".rs", ".java", ".c", ".cpp", ".h", ".hpp",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".bmp",
    ".pdf", ".doc", ".docx", ".xls", ".xlsx",
    ".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz",
    ".key", ".pem", ".crt", ".cer", ".pfx",
}

MAGIC_BYTES = {
    b"\x89PNG": "image/png",
    b"\xff\xd8\xff": "image/jpeg",
    b"GIF8": "image/gif",
    b"RIFF": "image/webp",
    b"\x1f\x8b": "application/gzip",
    b"\xfd7zXZ": "application/x-xz",
    b"BZh": "application/x-bzip2",
    b"PK\x03\x04": "application/zip",
    b"ustar": "application/x-tar",
    b"%PDF": "application/pdf",
    b"\xca\xfe\xba\xbe": "application/octet-stream",
    b"\x7fELF": "application/x-executable",
    b"MZ": "application/x-dosexec",
}

SHEBANG_PREFIX = b"#!"

def is_disabled() -> bool:
    global _disable_cache
    if os.environ.get("SYSTEMHELM_ENV") == "test":
        return os.path.exists(DISABLE_FLAG)
    now = time.monotonic()
    if _disable_cache is not None and (now - _disable_cache[0]) < _DISABLE_CACHE_TTL:
        return _disable_cache[1]
    val = os.path.exists(DISABLE_FLAG)
    _disable_cache = (now, val)
    return val


def is_executable_upload(filename: str) -> bool:
    _, ext = os.path.splitext(filename.lower())
    return ext in EXECUTABLE_EXTENSIONS


def is_allowed_upload(filename: str) -> bool:
    _, ext = os.path.splitext(filename.lower())
    return ext in UPLOAD_ALLOWED_EXTENSIONS or ext == ""


def validate_deb_magic(file_bytes: bytes) -> bool:
    """Check if bytes start with ar archive magic (!<arch>\\n)."""
    DEB_MAGIC = b"!<arch>\n"
    return file_bytes[:len(DEB_MAGIC)] == DEB_MAGIC


def validate_magic_bytes(file_bytes: bytes, filename: str) -> str | None:
    header = file_bytes[:512]
    for magic, mime in MAGIC_BYTES.items():
        if header.startswith(magic):
            if mime in ("application/x-executable", "application/x-dosexec"):
                return f"Blocked executable detected (MIME: {mime})"
            return None
    if header.startswith(SHEBANG_PREFIX):
        line_end = header.find(b"\n")
        if line_end == -1:
            line_end = len(header)
        shebang = header[:line_end].decode("utf-8", errors="replace").lower()
        for shell in ("bash", "sh", "zsh", "fish", "python", "perl", "ruby", "php", "node"):
            if shell in shebang:
                return f"Blocked script detected (shebang: {shebang[:80]})"
    return None

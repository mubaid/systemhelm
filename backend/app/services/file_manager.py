import errno
import grp
import json
import mimetypes
import os
import pwd
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import NamedTuple

from backend.app.schemas import FileContent, FileInfo
from backend.app.schemas import settings as app_settings

_DOWNLOAD_CHUNK_SIZE = 64 * 1024
_EUID_LOCK = threading.Lock()
_PROJECT_ROOT = str(Path(__file__).resolve().parents[3])


def _resolve_user_identity(username: str) -> tuple[int, int, list[int]]:
    pw = pwd.getpwnam(username)
    uid, gid = pw.pw_uid, pw.pw_gid
    all_gids = [gid]
    try:
        all_gids = [g.gr_gid for g in grp.getgrall() if username in g.gr_mem]
        if gid not in all_gids:
            all_gids.append(gid)
    except Exception:
        all_gids = [gid]
    return uid, gid, all_gids


def _reconstruct_worker_error(resp: dict) -> Exception:
    etype = resp.get("error_type", "RuntimeError")
    msg = resp.get("error_message", "File operation failed")
    if etype == "ZipTooLargeError":
        return ZipTooLargeError(int(resp.get("total", 0)), int(resp.get("limit", MAX_ZIP_SIZE)))
    if etype == "ZipItemError":
        return ZipItemError(msg)
    if etype == "PermissionError":
        return PermissionError(msg)
    if etype == "FileNotFoundError":
        return FileNotFoundError(msg)
    if etype == "ValueError":
        return ValueError(msg)
    if etype == "OSError":
        err = resp.get("errno")
        if err is not None:
            return OSError(int(err), msg)
        return OSError(msg)
    return RuntimeError(msg)


def _worker_env() -> dict[str, str]:
    env = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "PYTHONPATH": _PROJECT_ROOT,
        "SYSTEMHELM_BROWSE_ROOT": str(app_settings.file_browse_root),
    }
    if "SYSTEMHELM_ENV" in os.environ:
        env["SYSTEMHELM_ENV"] = os.environ["SYSTEMHELM_ENV"]
    return env


def _run_isolated_op(username: str, op: str, args: dict, fallback_fn):
    """Execute a file-manager op as *username* without mutating parent process EUID.

    When *username* maps to the current process's effective UID/GID (e.g. root
    or unit tests with stubbed identity), runs *fallback_fn* directly in-process.
    Otherwise spawns ``_fm_worker`` with ``user=uid, group=gid, extra_groups``
    so other threads in the parent worker never experience ``EACCES`` races.
    """
    uid, gid, all_gids = _resolve_user_identity(username)
    if uid == os.geteuid() and gid == os.getegid():
        return fallback_fn()

    payload = json.dumps({
        "op": op,
        "browse_root": str(app_settings.file_browse_root),
        "args": {**args, "username": username},
    })
    proc = subprocess.run(
        [sys.executable, "-m", "backend.app.services._fm_worker"],
        input=payload,
        capture_output=True,
        text=True,
        cwd=_PROJECT_ROOT,
        env=_worker_env(),
        user=uid,
        group=gid,
        extra_groups=all_gids,
        timeout=300,
    )
    if not proc.stdout.strip():
        raise OSError(proc.stderr.strip() or f"Isolated file worker failed (exit {proc.returncode})")
    resp = json.loads(proc.stdout)
    if not resp.get("ok"):
        raise _reconstruct_worker_error(resp)
    return resp["result"]


def _open_download_isolated(username: str, path: str, max_size: int, fallback_fn):
    """Open a file for download as *username* via SCM_RIGHTS fd-passing when
    dropping privileges, or directly when already running as that user."""
    uid, gid, all_gids = _resolve_user_identity(username)
    if uid == os.geteuid() and gid == os.getegid():
        return fallback_fn()

    parent_sock, child_sock = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        payload = json.dumps({
            "op": "open_download",
            "browse_root": str(app_settings.file_browse_root),
            "args": {"path": path, "max_size": max_size, "username": username},
        })
        proc = subprocess.Popen(
            [sys.executable, "-m", "backend.app.services._fm_worker", "--fd-sock", str(child_sock.fileno())],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=_PROJECT_ROOT,
            env=_worker_env(),
            user=uid,
            group=gid,
            extra_groups=all_gids,
            pass_fds=(child_sock.fileno(),),
            close_fds=True,
        )
        child_sock.close()
        assert proc.stdin is not None
        proc.stdin.write(payload.encode("utf-8"))
        proc.stdin.close()

        msg, fds, _flags, _addr = socket.recv_fds(parent_sock, 4096, 1)
        proc.wait(timeout=30)
        if not msg:
            stderr_text = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
            raise OSError(stderr_text or "Isolated download helper closed without response")
        resp = json.loads(msg.decode("utf-8"))
        if not resp.get("ok"):
            for fd in fds:
                try:
                    os.close(fd)
                except OSError:
                    pass
            raise _reconstruct_worker_error(resp)
        if not fds:
            raise OSError("Isolated download helper did not return a file descriptor")
        return fds[0], int(resp["size"]), str(resp["filename"])
    finally:
        try:
            parent_sock.close()
        except OSError:
            pass
        try:
            child_sock.close()
        except OSError:
            pass


def open_download_stream(safe_path):
    """Open *safe_path* for chunked download streaming."""
    import os as _os

    fd = _os.open(safe_path, _os.O_RDONLY | _os.O_NOFOLLOW)
    try:
        st = _os.fstat(fd)
        return fd, st.st_size, safe_path.name
    except Exception:
        _os.close(fd)
        raise


def read_download_chunk(fd, size=_DOWNLOAD_CHUNK_SIZE):
    """Read one chunk from an already-authorized download fd."""
    import os as _os

    return _os.read(fd, size)


def _run_as_user(username, func, *args, **kwargs):
    """Run *func* as *username*.

    If *func* carries an ``_isolated_op`` descriptor, executes in an isolated
    privilege-dropped subprocess whenever UID/GID differs from the current
    process (never mutating parent EUID). Direct arbitrary callables (used by
    unit tests) fall back to the locked euid-switch path.
    """
    isolated = getattr(func, "_isolated_op", None)
    if isolated is not None:
        op, op_args = isolated
        if op == "open_download":
            return _open_download_isolated(
                username,
                op_args["path"],
                int(op_args["max_size"]),
                lambda: func(*args, **kwargs),
            )
        return _run_isolated_op(username, op, op_args, lambda: func(*args, **kwargs))

    uid, gid, all_gids = _resolve_user_identity(username)
    with _EUID_LOCK:
        old_euid = os.geteuid()
        old_egid = os.getegid()
        old_groups = os.getgroups()
        try:
            os.setgroups(all_gids)
            os.setegid(gid)
            os.seteuid(uid)
            return func(*args, **kwargs)
        finally:
            os.seteuid(old_euid)
            os.setegid(old_egid)
            os.setgroups(old_groups)


BINARY_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.gif', '.ico', '.svg', '.webp', '.bmp',
                     '.mp3', '.mp4', '.avi', '.mov', '.mkv', '.webm',
                     '.zip', '.tar', '.gz', '.bz2', '.xz', '.rar', '.7z',
                     '.pyc', '.pyo', '.so', '.o', '.a',
                     '.db', '.sqlite', '.sqlite3',
                     '.woff', '.woff2', '.ttf', '.eot'}


_BLOCKED_PATHS = {
    "/etc/shadow", "/etc/gshadow", "/etc/passwd-", "/etc/shadow-",
    "/etc/gshadow-", "/proc/kcore",
}
_BLOCKED_PREFIXES = ("/proc/", "/sys/", "/dev/")


def _safe_path(path: str, require_jail: bool = True) -> Path:
    raw = Path(path)
    resolved = raw.resolve()
    browse_root = Path(app_settings.file_browse_root).resolve()
    if browse_root != Path("/"):
        if not resolved.is_relative_to(browse_root):
            raise PermissionError(f"Access denied: path outside browse root {browse_root}")
    else:
        for blocked in _BLOCKED_PATHS:
            if str(resolved) == blocked:
                raise PermissionError(f"Access denied: {resolved}")
        for prefix in _BLOCKED_PREFIXES:
            if str(resolved).startswith(prefix):
                raise PermissionError(f"Access denied: {resolved}")
    if require_jail and resolved != Path("/"):
        jailed = Path("/").resolve()
        if resolved == jailed:
            return resolved
        root_inodes = set()
        try:
            root_stat = Path("/").stat()
            root_inodes.add((root_stat.st_dev, root_stat.st_ino))
        except OSError:
            pass
        if _is_symlink_attack(raw):
            raise PermissionError("Symbolic link traversal detected")
    return resolved


def _is_symlink_attack(path: Path) -> bool:
    try:
        if path.is_symlink():
            target = path.resolve()
            for prefix in _BLOCKED_PREFIXES:
                if str(target).startswith(prefix):
                    return True
            for blocked in _BLOCKED_PATHS:
                if str(target) == blocked:
                    return True
        for parent in path.parents:
            if parent.is_symlink():
                target = parent.resolve()
                for prefix in _BLOCKED_PREFIXES:
                    if str(target).startswith(prefix):
                        return True
                for blocked in _BLOCKED_PATHS:
                    if str(target) == blocked:
                        return True
    except OSError:
        pass
    return False


def _get_file_info(entry: os.DirEntry, parent_path: str) -> FileInfo:
    try:
        st = entry.stat(follow_symlinks=False)
    except OSError:
        return FileInfo(
            name=entry.name,
            path=os.path.join(parent_path, entry.name),
            is_dir=False, is_file=False, is_link=entry.is_symlink(),
            permissions="?", octal="?", owner="?", group="?",
        )

    is_link = entry.is_symlink()
    is_dir = entry.is_dir(follow_symlinks=False)
    is_file = entry.is_file(follow_symlinks=False)

    mode = stat.S_IMODE(st.st_mode)
    try:
        owner = pwd.getpwuid(st.st_uid).pw_name
    except KeyError:
        owner = str(st.st_uid)
    try:
        group = grp.getgrgid(st.st_gid).gr_name
    except KeyError:
        group = str(st.st_gid)

    ext = os.path.splitext(entry.name)[1].lower()
    mime = ""
    if is_file and not is_link:
        mime, _ = mimetypes.guess_type(entry.name)
        if not mime and ext in BINARY_EXTENSIONS:
            mime = "application/octet-stream"

    return FileInfo(
        name=entry.name,
        path=os.path.join(parent_path, entry.name),
        is_dir=is_dir,
        is_file=is_file,
        is_link=is_link,
        size=st.st_size if is_file else 0,
        permissions=_mode_to_str(mode),
        octal=oct(mode)[2:],
        owner=owner,
        group=group,
        modified=st.st_mtime,
        mime_type=mime or "",
    )


def _mode_to_str(mode: int) -> str:
    parts = []
    for who in ("USR", "GRP", "OTH"):
        for what, letter in [("R", "r"), ("W", "w"), ("X", "x")]:
            flag = getattr(stat, f"S_I{what}{who}")
            parts.append(letter if mode & flag else "-")
        if who != "OTH":
            flag_s = getattr(stat, f"S_IS{who[0]}ID")
            if mode & flag_s:
                parts[-1] = "s" if parts[-1] == "x" else "S"
    return "".join(parts)


def _list_directory_impl(path: str) -> list[FileInfo]:
    safe = _safe_path(path)
    if not safe.is_dir():
        return []
    entries = []
    with os.scandir(str(safe)) as it:
        for entry in it:
            entries.append(_get_file_info(entry, str(safe)))
    entries.sort(key=lambda e: (not e.is_dir, e.name.lower()))
    return entries


def list_directory(path: str, username: str) -> list[FileInfo]:
    res = _run_isolated_op(username, "list_directory", {"path": path}, lambda: _list_directory_impl(path))
    if res and isinstance(res[0], dict):
        return [FileInfo(**item) for item in res]
    return res


def _read_file_impl(path: str) -> FileContent:
    safe = _safe_path(path)
    if not safe.is_file():
        raise ValueError(f"Not a file: {path}")
    if safe.is_symlink():
        raise ValueError("Refusing to read through symlink")
    if safe.stat().st_size > 5 * 1024 * 1024:
        raise ValueError("File too large to edit (max 5MB)")
    ext = safe.suffix.lower()
    is_binary = ext in BINARY_EXTENSIONS
    if not is_binary:
        try:
            with open(safe, "r", encoding="utf-8") as f:
                return FileContent(path=str(safe), content=f.read(), encoding="utf-8", is_binary=False)
        except UnicodeDecodeError:
            is_binary = True
    with open(safe, "rb") as f:
        raw = f.read()
    return FileContent(path=str(safe), content=raw.hex(), encoding="hex", is_binary=True)


def read_file(path: str, username: str) -> FileContent:
    res = _run_isolated_op(username, "read_file", {"path": path}, lambda: _read_file_impl(path))
    return FileContent(**res) if isinstance(res, dict) else res


def _write_file_impl(path: str, content: str, encoding: str = "utf-8") -> dict:
    safe = _safe_path(path)
    if safe.is_symlink():
        return {"status": "error", "message": "Refusing to write through symlink"}
    try:
        if encoding == "hex":
            try:
                raw = bytes.fromhex(content)
            except ValueError:
                return {"status": "error", "message": f"Invalid hex content for: {safe.name}"}
            with open(safe, "wb") as f:
                f.write(raw)
        else:
            with open(safe, "w", encoding="utf-8") as f:
                f.write(content)
        return {"status": "ok", "message": f"File saved: {safe.name}"}
    except PermissionError:
        return {"status": "error", "message": f"Permission denied: {path}"}
    except OSError as e:
        return {"status": "error", "message": str(e)}


def write_file(path: str, content: str, encoding: str = "utf-8", username: str = "root") -> dict:
    return _run_isolated_op(
        username,
        "write_file",
        {"path": path, "content": content, "encoding": encoding},
        lambda: _write_file_impl(path, content, encoding),
    )


def _create_item_impl(path: str, is_dir: bool = False) -> dict:
    safe = _safe_path(path)
    try:
        if is_dir:
            safe.mkdir(parents=True, exist_ok=False)
        else:
            safe.parent.mkdir(parents=True, exist_ok=True)
            safe.touch()
        return {"status": "ok", "message": f"Created: {safe.name}"}
    except FileExistsError:
        return {"status": "error", "message": f"Already exists: {path}"}
    except OSError as e:
        return {"status": "error", "message": str(e)}


def create_item(path: str, is_dir: bool = False, username: str = "root") -> dict:
    return _run_isolated_op(
        username,
        "create_item",
        {"path": path, "is_dir": is_dir},
        lambda: _create_item_impl(path, is_dir),
    )


def _rename_item_impl(old_path: str, new_name: str) -> dict:
    if not new_name or new_name in (".", "..") or "/" in new_name or "\\" in new_name:
        return {"status": "error", "message": f"Invalid file name: {new_name!r}"}
    try:
        old = _safe_path(old_path)
    except PermissionError as e:
        return {"status": "error", "message": str(e)}
    try:
        new = _safe_path(str(old.parent / new_name))
    except PermissionError as e:
        return {"status": "error", "message": str(e)}
    try:
        old.rename(new)
        return {"status": "ok", "message": f"Renamed to: {new_name}"}
    except OSError as e:
        return {"status": "error", "message": str(e)}


def rename_item(old_path: str, new_name: str, username: str = "root") -> dict:
    return _run_isolated_op(
        username,
        "rename_item",
        {"old_path": old_path, "new_name": new_name},
        lambda: _rename_item_impl(old_path, new_name),
    )


def _delete_item_impl(path: str) -> dict:
    safe = _safe_path(path)
    if safe.is_symlink():
        return {"status": "error", "message": "Refusing to delete symlink directly"}
    try:
        if safe.is_dir():
            shutil.rmtree(str(safe))
        else:
            safe.unlink()
        return {"status": "ok", "message": f"Deleted: {safe.name}"}
    except OSError as e:
        return {"status": "error", "message": str(e)}


def delete_item(path: str, username: str = "root") -> dict:
    return _run_isolated_op(
        username,
        "delete_item",
        {"path": path},
        lambda: _delete_item_impl(path),
    )


def _change_permissions_impl(path: str, mode: str) -> dict:
    safe = _safe_path(path)
    if len(mode) > 4:
        return {"status": "error", "message": f"Invalid octal mode: {mode}"}
    try:
        mode_int = int(mode, 8)
    except ValueError:
        return {"status": "error", "message": f"Invalid octal mode: {mode}"}
    if mode_int & 0o7000:
        return {"status": "error", "message": "Refusing to set setuid/setgid/sticky bits"}
    try:
        os.chmod(str(safe), mode_int)
        return {"status": "ok", "message": f"Permissions changed to {mode}"}
    except OSError as e:
        return {"status": "error", "message": str(e)}


def change_permissions(path: str, mode: str, username: str = "root") -> dict:
    return _run_isolated_op(
        username,
        "change_permissions",
        {"path": path, "mode": mode},
        lambda: _change_permissions_impl(path, mode),
    )


def _create_archive_impl(paths: list[str], archive_path: str, fmt: str = "zip") -> dict:
    archive_safe = _safe_path(archive_path)
    resolved_paths = [_safe_path(p) for p in paths]
    for p in resolved_paths:
        if not p.exists():
            return {"status": "error", "message": f"Path not found: {p}"}
    try:
        archive_dir = archive_safe.parent
        archive_dir.mkdir(parents=True, exist_ok=True)
        if fmt == "zip":
            import zipfile
            with zipfile.ZipFile(str(archive_safe), "w", zipfile.ZIP_DEFLATED) as zf:
                for src in resolved_paths:
                    if src.is_file():
                        zf.write(str(src), src.name)
                    elif src.is_dir():
                        for root, dirs, files in os.walk(str(src)):
                            for f in files:
                                fp = os.path.join(root, f)
                                zf.write(fp, os.path.relpath(fp, str(src.parent)))
        else:
            import tarfile
            modes = {"gztar": "w:gz", "bztar": "w:bz2", "xztar": "w:xz"}
            with tarfile.open(str(archive_safe), modes.get(fmt, "w")) as tf:
                for src in resolved_paths:
                    tf.add(str(src), arcname=src.name)
        return {"status": "ok", "message": f"Archive created: {archive_safe.name}"}
    except OSError as e:
        return {"status": "error", "message": str(e)}


def create_archive(paths: list[str], archive_path: str, fmt: str = "zip", username: str = "root") -> dict:
    return _run_isolated_op(
        username,
        "create_archive",
        {"paths": paths, "archive_path": archive_path, "fmt": fmt},
        lambda: _create_archive_impl(paths, archive_path, fmt),
    )


def _extract_archive_impl(path: str, dest: str = "") -> dict:
    safe = _safe_path(path)
    if not safe.is_file():
        return {"status": "error", "message": f"Not a file: {path}"}
    extract_dest = _safe_path(dest) if dest else safe.parent
    ext = safe.suffix.lower()
    name = safe.stem.lower()
    try:
        if ext == ".zip":
            import zipfile
            dest_resolved = Path(str(extract_dest)).resolve()
            with zipfile.ZipFile(str(safe), "r") as zf:
                infos = zf.infolist()
                for info in infos:
                    member_path = (dest_resolved / info.filename).resolve()
                    if not member_path.is_relative_to(dest_resolved):
                        return {"status": "error", "message": f"Archive contains path traversal: {info.filename}"}
                    if stat.S_ISLNK(info.external_attr >> 16):
                        return {"status": "error", "message": f"Archive contains symlink: {info.filename}"}
                for info in infos:
                    member_path = (dest_resolved / info.filename).resolve()
                    if not member_path.is_relative_to(dest_resolved):
                        return {"status": "error", "message": f"Archive contains path traversal: {info.filename}"}
                    if info.is_dir():
                        member_path.mkdir(parents=True, exist_ok=True)
                        continue
                    member_path.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info, "r") as src, open(member_path, "wb") as dst:
                        shutil.copyfileobj(src, dst)
        elif ext in (".gz", ".bz2", ".xz") and name.endswith((".tar", ".tgz")):
            import tarfile
            if sys.version_info < (3, 11) or not hasattr(tarfile, "data_filter"):
                return {"status": "error", "message": "tar extraction requires Python 3.11+"}
            with tarfile.open(str(safe), f"r:{ext.lstrip('.')}z" if ext != ".xz" else "r:xz") as tf:
                tf.extractall(str(extract_dest), filter='data')
        elif ext == ".tar":
            import tarfile
            if sys.version_info < (3, 11) or not hasattr(tarfile, "data_filter"):
                return {"status": "error", "message": "tar extraction requires Python 3.11+"}
            with tarfile.open(str(safe), "r:") as tf:
                tf.extractall(str(extract_dest), filter='data')
        else:
            return {"status": "error", "message": f"Unsupported archive format: {ext}"}
        return {"status": "ok", "message": f"Extracted to: {extract_dest}"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


def extract_archive(path: str, dest: str = "", username: str = "root") -> dict:
    return _run_isolated_op(
        username,
        "extract_archive",
        {"path": path, "dest": dest},
        lambda: _extract_archive_impl(path, dest),
    )


def _upload_file_impl(target_path: str, file_content: bytes) -> dict:
    safe = _safe_path(target_path)
    if safe.is_symlink():
        return {"status": "error", "message": "Refusing to upload through symlink"}
    try:
        with open(safe, "wb") as f:
            f.write(file_content)
        return {"status": "ok"}
    except PermissionError:
        return {"status": "error", "message": f"Permission denied: {target_path}"}
    except OSError as e:
        return {"status": "error", "message": str(e)}


def upload_file(target_path: str, file_content: bytes, username: str = "root") -> dict:
    return _run_isolated_op(
        username,
        "upload_file",
        {"target_path": target_path, "content_hex": file_content.hex()},
        lambda: _upload_file_impl(target_path, file_content),
    )


def _upload_file_from_disk_impl(target_path: str, src_path: str) -> dict:
    safe = _safe_path(target_path)
    if safe.is_symlink():
        return {"status": "error", "message": "Refusing to upload through symlink"}
    try:
        try:
            os.replace(src_path, str(safe))
        except OSError as e:
            if e.errno != errno.EXDEV:
                raise
            shutil.copyfile(src_path, str(safe))
            os.unlink(src_path)
        return {"status": "ok"}
    except PermissionError:
        return {"status": "error", "message": f"Permission denied: {target_path}"}
    except OSError as e:
        return {"status": "error", "message": str(e)}


def upload_file_from_disk(target_path: str, src_path: str, username: str = "root") -> dict:
    """Move an already-spooled temp file to *target_path* as *username*."""
    uid, gid, _ = _resolve_user_identity(username)
    if uid != os.geteuid() or gid != os.getegid():
        try:
            os.chown(src_path, uid, gid)
        except OSError:
            pass
    return _run_isolated_op(
        username,
        "upload_file_from_disk",
        {"target_path": target_path, "src_path": src_path},
        lambda: _upload_file_from_disk_impl(target_path, src_path),
    )


MAX_ZIP_SIZE = 50 * 1024 * 1024  # 50MB
MAX_ZIP_MEMBERS = 2000
_ZIP_CHUNK_SIZE = 64 * 1024
_ZIP_COMPRESS_LEVEL = 6


class ZipItemError(ValueError):
    """A selected path cannot go into the archive (unsafe, missing, too many)."""


class ZipTooLargeError(Exception):
    """Combined size of the selection exceeds ``MAX_ZIP_SIZE``."""

    def __init__(self, total: int, limit: int = MAX_ZIP_SIZE):
        self.total = total
        self.limit = limit
        super().__init__(
            f"Selection is too large: {_human_size(total)} of "
            f"{_human_size(limit)} maximum. Select fewer or smaller files."
        )


def _human_size(num: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if abs(num) < 1024 or unit == "GB":
            return f"{num:.0f} {unit}" if unit == "B" else f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} GB"


class _ZipMember(NamedTuple):
    path: Path
    arcname: str
    is_dir: bool
    size: int
    mtime: float


def _zip_datetime(mtime: float) -> tuple[int, int, int, int, int, int]:
    try:
        parts = time.localtime(mtime)[:6]
    except (ValueError, OSError, OverflowError):
        parts = time.localtime()[:6]
    if parts[0] < 1980:
        parts = (1980, 1, 1, 0, 0, 0)
    return tuple(parts)  # type: ignore[return-value]


def _walk_error(err: OSError):
    raise err


def _iter_zip_members(paths: list[str], limit: int = MAX_ZIP_SIZE):
    if not paths:
        raise ZipItemError("No files selected")
    if any(not p or not p.strip() for p in paths):
        raise ZipItemError("Selection contains an empty path")
    if len(paths) > MAX_ZIP_MEMBERS:
        raise ZipItemError(f"Too many items selected (maximum {MAX_ZIP_MEMBERS})")

    used: set[str] = set()
    state = {"total": 0, "count": 0}

    def _account(size: int):
        state["count"] += 1
        if state["count"] > MAX_ZIP_MEMBERS:
            raise ZipItemError(f"Too many items in archive (maximum {MAX_ZIP_MEMBERS})")
        state["total"] += size
        if state["total"] > limit:
            raise ZipTooLargeError(state["total"], limit)

    def _unique(name: str) -> str:
        if name not in used:
            used.add(name)
            return name
        head, _, tail = name.rpartition("/")
        stem, ext = os.path.splitext(tail)
        for n in range(2, 1000):
            numbered = f"{stem} ({n}){ext}"
            candidate = f"{head}/{numbered}" if head else numbered
            if candidate not in used:
                used.add(candidate)
                return candidate
        raise ZipItemError(f"Could not find a unique archive name for: {name}")

    for raw in paths:
        safe = _safe_path(raw)
        if not safe.exists():
            raise FileNotFoundError(str(safe))
        if safe.is_dir():
            top = _unique(safe.name + "/")
            st = safe.stat()
            _account(0)
            yield _ZipMember(safe, top, True, 0, st.st_mtime)
            for root, dirs, files in os.walk(str(safe), followlinks=False, onerror=_walk_error):
                dirs[:] = sorted(d for d in dirs if not os.path.islink(os.path.join(root, d)))
                for d in dirs:
                    sub = Path(root) / d
                    rel = os.path.relpath(str(sub), str(safe))
                    yield _ZipMember(sub, f"{top}{rel}/", True, 0, sub.stat().st_mtime)
                for f in sorted(files):
                    sub = Path(root) / f
                    if sub.is_symlink():
                        continue
                    st = sub.stat()
                    rel = os.path.relpath(str(sub), str(safe))
                    _account(st.st_size)
                    yield _ZipMember(sub, f"{top}{rel}", False, st.st_size, st.st_mtime)
        else:
            st = safe.stat()
            if not stat.S_ISREG(st.st_mode):
                raise ZipItemError(f"Not a regular file: {raw}")
            _account(st.st_size)
            yield _ZipMember(safe, _unique(safe.name), False, st.st_size, st.st_mtime)


def _measure_zip_download_impl(paths: list[str]) -> dict:
    total = 0
    files = 0
    dirs = 0
    for m in _iter_zip_members(paths):
        if m.is_dir:
            dirs += 1
        else:
            files += 1
            total += m.size
    return {
        "file_count": files,
        "dir_count": dirs,
        "total_size": total,
        "max_size": MAX_ZIP_SIZE,
    }


def measure_zip_download(paths: list[str], username: str) -> dict:
    return _run_isolated_op(
        username,
        "measure_zip_download",
        {"paths": paths},
        lambda: _measure_zip_download_impl(paths),
    )


def _write_zip_archive(dest: str, entries: list[dict]) -> None:
    import zipfile

    open_fds = {e["fd"] for e in entries if e["fd"] is not None}
    try:
        with zipfile.ZipFile(
            dest, "w", zipfile.ZIP_DEFLATED, compresslevel=_ZIP_COMPRESS_LEVEL
        ) as zf:
            for e in entries:
                zinfo = zipfile.ZipInfo(e["arcname"], date_time=_zip_datetime(e["mtime"]))
                zinfo.create_system = 3
                if e["is_dir"]:
                    zinfo.external_attr = ((stat.S_IFDIR | 0o755) << 16) | 0x10
                    zf.writestr(zinfo, b"")
                    continue
                zinfo.compress_type = zipfile.ZIP_DEFLATED
                zinfo.file_size = e["size"]
                zinfo.external_attr = (stat.S_IFREG | 0o644) << 16
                fd = e["fd"]
                try:
                    src = os.fdopen(fd, "rb")
                except BaseException:
                    os.close(fd)
                    raise
                open_fds.discard(fd)
                with src, zf.open(zinfo, "w") as dst:
                    shutil.copyfileobj(src, dst, _ZIP_CHUNK_SIZE)
    finally:
        for fd in open_fds:
            try:
                os.close(fd)
            except OSError:
                pass


def _create_zip_download_impl(paths: list[str]) -> dict:
    entries = []
    files = 0
    dirs = 0
    total = 0
    for m in _iter_zip_members(paths):
        entry = {"arcname": m.arcname, "is_dir": m.is_dir, "size": m.size,
                 "mtime": m.mtime, "fd": None}
        if not m.is_dir:
            fd = os.open(str(m.path), os.O_RDONLY | os.O_NOFOLLOW)
            try:
                fst = os.fstat(fd)
                if not stat.S_ISREG(fst.st_mode):
                    raise ZipItemError(f"Not a regular file: {m.path}")
                entry["size"] = fst.st_size
                entry["fd"] = fd
            except BaseException:
                os.close(fd)
                raise
            files += 1
            total += entry["size"]
        else:
            dirs += 1
        entries.append(entry)

    fd, tmp_path = tempfile.mkstemp(prefix="systemhelm-zip-", suffix=".zip")
    os.close(fd)
    try:
        _write_zip_archive(tmp_path, entries)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
    return {
        "path": tmp_path,
        "filename": zip_download_name(
            paths, sole_dir_name=entries[0]["arcname"].rstrip("/")
            if len(paths) == 1 and entries and entries[0]["is_dir"] else ""
        ),
        "file_count": files,
        "dir_count": dirs,
        "total_size": total,
    }


def create_zip_download(paths: list[str], username: str) -> dict:
    return _run_isolated_op(
        username,
        "create_zip_download",
        {"paths": paths},
        lambda: _create_zip_download_impl(paths),
    )


def zip_download_name(paths: list[str], sole_dir_name: str = "") -> str:
    base = "files"
    if sole_dir_name:
        base = sole_dir_name
    elif paths:
        first = Path(paths[0])
        base = first.parent.name or first.name or base
    base = re.sub(r"[^A-Za-z0-9._-]+", "-", base).strip("-._") or "files"
    return f"{base[:60]}-{time.strftime('%Y%m%d-%H%M%S')}.zip"

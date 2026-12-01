"""Isolated privilege-dropped file-manager helper subprocess.

Spawned by `backend.app.services.file_manager` with ``subprocess.Popen(...,
user=uid, group=gid, extra_groups=all_gids)`` so the parent Uvicorn/Gunicorn
worker NEVER calls ``os.seteuid()``/``os.setegid()``/``os.setgroups()`` in a
multi-threaded process.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
from pathlib import Path

from backend.app.schemas import settings as app_settings
from backend.app.services import file_manager as fm


def _serialize_error(exc: BaseException) -> dict:
    payload = {
        "ok": False,
        "error_type": type(exc).__name__,
        "error_message": str(exc),
    }
    if isinstance(exc, fm.ZipTooLargeError):
        payload["total"] = exc.total
        payload["limit"] = exc.limit
    if isinstance(exc, OSError) and exc.errno is not None:
        payload["errno"] = exc.errno
    return payload


def _dispatch(op: str, args: dict, fd_sock_num: int | None) -> dict:
    username = args.get("username", "root")
    if op == "list_directory":
        items = fm._list_directory_impl(args["path"])
        return {"ok": True, "result": [item.model_dump() for item in items]}
    if op == "read_file":
        content = fm._read_file_impl(args["path"])
        return {"ok": True, "result": content.model_dump()}
    if op == "write_file":
        return {"ok": True, "result": fm._write_file_impl(args["path"], args["content"], args["encoding"])}
    if op == "create_item":
        return {"ok": True, "result": fm._create_item_impl(args["path"], args["is_dir"])}
    if op == "rename_item":
        return {"ok": True, "result": fm._rename_item_impl(args["old_path"], args["new_name"])}
    if op == "delete_item":
        return {"ok": True, "result": fm._delete_item_impl(args["path"])}
    if op == "change_permissions":
        return {"ok": True, "result": fm._change_permissions_impl(args["path"], args["mode"])}
    if op == "create_archive":
        return {"ok": True, "result": fm._create_archive_impl(args["paths"], args["archive_path"], args["fmt"])}
    if op == "extract_archive":
        return {"ok": True, "result": fm._extract_archive_impl(args["path"], args["dest"])}
    if op == "upload_file":
        raw = bytes.fromhex(args["content_hex"])
        return {"ok": True, "result": fm._upload_file_impl(args["target_path"], raw)}
    if op == "upload_file_from_disk":
        return {"ok": True, "result": fm._upload_file_from_disk_impl(args["target_path"], args["src_path"])}
    if op == "measure_zip_download":
        return {"ok": True, "result": fm._measure_zip_download_impl(args["paths"])}
    if op == "create_zip_download":
        return {"ok": True, "result": fm._create_zip_download_impl(args["paths"])}
    if op == "is_dir":
        safe = fm._safe_path(args["path"])
        return {"ok": True, "result": safe.is_dir()}
    if op == "open_download":
        if fd_sock_num is None:
            raise RuntimeError("open_download requires --fd-sock")
        path = args["path"]
        max_size = int(args["max_size"])
        safe = fm._safe_path(path)
        if safe.is_symlink():
            raise PermissionError(f"Refusing to download through symlink: {path}")
        if not safe.is_file():
            raise FileNotFoundError(str(safe))
        if safe.stat().st_size > max_size:
            raise ValueError(f"File too large. Maximum size is {max_size // (1024 * 1024)}MB")
        fd, size, filename = fm.open_download_stream(safe)
        try:
            sock = socket.fromfd(fd_sock_num, socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                meta = json.dumps({"ok": True, "size": size, "filename": filename}).encode("utf-8")
                socket.send_fds(sock, [meta], [fd])
            finally:
                sock.close()
        finally:
            os.close(fd)
        return {"ok": True, "result": {"size": size, "filename": filename}}
    raise ValueError(f"Unknown file-manager op: {op} (user={username})")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fd-sock", type=int, default=None)
    cli_args = parser.parse_args()

    raw_in = sys.stdin.read()
    try:
        req = json.loads(raw_in)
        browse_root = req.get("browse_root")
        if browse_root:
            app_settings.file_browse_root = str(Path(browse_root))
        resp = _dispatch(req["op"], req.get("args") or {}, cli_args.fd_sock)
    except BaseException as exc:  # noqa: BLE001 — serialized back to parent
        resp = _serialize_error(exc)
        if cli_args.fd_sock is not None:
            try:
                sock = socket.fromfd(cli_args.fd_sock, socket.AF_UNIX, socket.SOCK_STREAM)
                try:
                    sock.sendall(json.dumps(resp).encode("utf-8"))
                finally:
                    sock.close()
            except OSError:
                pass
    sys.stdout.write(json.dumps(resp))
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

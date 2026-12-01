import asyncio
import mimetypes
import os
import re
from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, Query
from fastapi.responses import FileResponse, StreamingResponse
from starlette.background import BackgroundTask
from backend.app.schemas import (
    FileInfo, FileContent, FileRename, FileCreate, FilePermissions, FileArchive,
    FileZip,
)
from backend.app.services.file_manager import (
    list_directory, read_file, write_file, create_item,
    rename_item, delete_item, change_permissions, create_archive,
    extract_archive, upload_file_from_disk, _safe_path, _run_as_user,
    _DOWNLOAD_CHUNK_SIZE, open_download_stream,
    read_download_chunk, measure_zip_download, create_zip_download,
    ZipItemError, ZipTooLargeError,
)
from backend.app.dependencies import get_current_user, requires_admin

router = APIRouter(prefix="/api/files", tags=["files"])

MAX_UPLOAD_SIZE = 50 * 1024 * 1024  # 50MB
MAX_PREVIEW_SIZE = 500 * 1024 * 1024  # 500MB for Range-streamed media/PDF preview

# Explicit allowlist of MIME types safe to serve inline for browser preview.
# Never includes text/html or application/xhtml+xml (XSS risk).
_INLINE_PREVIEW_MIMES: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".ico": "image/x-icon",
    ".avif": "image/avif",
    ".svg": "image/svg+xml",
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".webm": "video/webm",
    ".ogv": "video/ogg",
    ".mov": "video/quicktime",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".flac": "audio/flac",
    ".aac": "audio/aac",
    ".m4a": "audio/mp4",
    ".opus": "audio/opus",
    ".pdf": "application/pdf",
}
_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def _zip_http_error(exc: Exception) -> HTTPException:
    """Map a ZIP-download failure to its HTTP status.

    Order matters: the specific branches must precede the OSError catch-all
    (FileNotFoundError and PermissionError are OSError subclasses).
    """
    if isinstance(exc, ZipTooLargeError):
        return HTTPException(status_code=413, detail=str(exc))
    if isinstance(exc, ZipItemError):
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, FileNotFoundError):
        return HTTPException(status_code=404, detail=f"Path not found: {exc}")
    if isinstance(exc, PermissionError):
        return HTTPException(status_code=403, detail="Permission denied")
    if isinstance(exc, OSError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=500, detail="Failed to build the ZIP archive")


@router.get("", response_model=list[FileInfo])
def get_files(
    path: str = Query("/"),
    username: str = Depends(get_current_user),
):
    try:
        return list_directory(path, username)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))


@router.get("/content", response_model=FileContent)
def get_file_content(
    path: str = Query(...),
    username: str = Depends(get_current_user),
):
    try:
        return read_file(path, username)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/content")
def save_file_content(
    body: FileContent,
    username: str = Depends(get_current_user),
):
    result = write_file(body.path, body.content, body.encoding, username)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.post("/content/root")
def save_file_content_as_root(
    body: FileContent,
    _admin: str = Depends(requires_admin),
):
    result = write_file(body.path, body.content, body.encoding, "root")
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.post("")
def create_file_or_dir(
    body: FileCreate,
    username: str = Depends(get_current_user),
):
    result = create_item(body.path, body.is_dir, username)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.put("/rename")
def rename_file(
    body: FileRename,
    username: str = Depends(get_current_user),
):
    result = rename_item(body.old_path, body.new_name, username)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.delete("")
def delete_file(
    path: str = Query(...),
    username: str = Depends(get_current_user),
):
    result = delete_item(path, username)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.patch("/permissions")
def update_permissions(
    body: FilePermissions,
    username: str = Depends(get_current_user),
):
    result = change_permissions(body.path, body.mode, username)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.post("/upload")
async def upload_file_endpoint(
    file: UploadFile,
    path: str = Query(...),
    username: str = Depends(get_current_user),
):
    import posixpath
    import tempfile
    from backend.app.services.security_policy import is_allowed_upload, validate_magic_bytes
    safe_name = posixpath.basename(file.filename or "upload")
    if "/" in safe_name or "\\" in safe_name or safe_name in (".", ".."):
        raise HTTPException(status_code=400, detail="Invalid filename")
    _, ext = os.path.splitext(safe_name.lower())
    if not is_allowed_upload(safe_name):
        raise HTTPException(status_code=400, detail=f"File type not allowed: {ext or 'unknown extension'}")
    # Resolve + jail-check the destination FIRST, before consuming any body
    # bytes. `_safe_path` raises PermissionError outside the jail.
    # `isdir` runs inside the user context so permission errors surface as 400
    # here instead of leaking through the later write.
    try:
        dest = _safe_path(path)
    except PermissionError as e:
        raise HTTPException(status_code=400, detail=str(e))

    def _isdir_as_user():
        return dest.is_dir()

    _isdir_as_user._isolated_op = ("is_dir", {"path": str(dest)})
    try:
        dest_is_dir = await asyncio.to_thread(_run_as_user, username, _isdir_as_user)
    except PermissionError as e:
        raise HTTPException(status_code=400, detail=str(e))
    target = os.path.join(str(dest), safe_name) if dest_is_dir else str(dest)
    # Stream the body to a temp file in 64 KB chunks, enforcing the 50 MB cap
    # DURING streaming (abort + 413 past the cap, never holding the full body
    # in memory). The header prefix is retained for magic-byte validation.
    # The spool lives in the destination dir (same filesystem), so the final
    # `os.replace` is atomic — /tmp may be a different device (tmpfs).
    UPLOAD_CHUNK_SIZE = 64 * 1024
    header = b""
    uploaded = 0
    spool_dir = str(dest if dest_is_dir else dest.parent)
    try:
        tmp = tempfile.NamedTemporaryFile(delete=False, dir=spool_dir)
    except OSError as e:
        raise HTTPException(status_code=400, detail=str(e))
    try:
        while True:
            chunk = await file.read(UPLOAD_CHUNK_SIZE)
            if not chunk:
                break
            uploaded += len(chunk)
            if uploaded > MAX_UPLOAD_SIZE:
                raise HTTPException(status_code=413, detail=f"File too large. Maximum size is {MAX_UPLOAD_SIZE // (1024*1024)}MB")
            if len(header) < 512:
                header += chunk[: 512 - len(header)]
            await asyncio.to_thread(tmp.write, chunk)
        tmp.close()
    except HTTPException:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass
        raise
    except Exception:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass
        raise
    try:
        magic_error = validate_magic_bytes(header, safe_name)
        if magic_error:
            raise HTTPException(status_code=400, detail=magic_error)
        result = await asyncio.to_thread(upload_file_from_disk, target, tmp.name, username)
    finally:
        # upload_file_from_disk moves the temp file into place; on any error
        # path (magic rejection, error dict) remove the spooled temp file.
        try:
            os.unlink(tmp.name)
        except OSError:
            pass
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return {"status": "ok", "message": f"Uploaded: {safe_name}"}


@router.post("/archive")
def create_archive_endpoint(
    body: FileArchive,
    username: str = Depends(get_current_user),
):
    result = create_archive(body.paths, body.archive_path, body.format, username)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.post("/extract")
def extract_archive_endpoint(
    path: str = Query(...),
    dest: str = Query(""),
    username: str = Depends(get_current_user),
):
    result = extract_archive(path, dest, username)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.get("/download")
def download_file(
    path: str = Query(...),
    username: str = Depends(get_current_user),
):
    # Gate 2c shape kept: _safe_path + 50 MB cap, resolved inside the user
    # context. The fd is opened inside _run_as_user (never as root) and each
    # 64 KB chunk is read while the euid lock is held (read-then-yield per
    # chunk); only the network yield happens outside the lock. Range support
    # is out of scope: no Range/Accept-Ranges handling here.
    def _open_for_download():
        safe = _safe_path(path)
        if safe.is_symlink():
            raise PermissionError(f"Refusing to download through symlink: {path}")
        if not safe.is_file():
            raise FileNotFoundError(str(safe))
        if safe.stat().st_size > MAX_UPLOAD_SIZE:
            raise ValueError(f"File too large. Maximum size is {MAX_UPLOAD_SIZE // (1024*1024)}MB")
        return open_download_stream(safe)

    _open_for_download._isolated_op = ("open_download", {"path": path, "max_size": MAX_UPLOAD_SIZE})
    try:
        fd, size, filename = _run_as_user(username, _open_for_download)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="File not found")
    except PermissionError:
        raise HTTPException(status_code=403, detail="Permission denied")
    except ValueError as e:
        raise HTTPException(status_code=413, detail=str(e))
    except OSError:
        raise HTTPException(status_code=404, detail="File not found")

    def _stream_chunks():
        try:
            while True:
                chunk = read_download_chunk(fd, _DOWNLOAD_CHUNK_SIZE)
                if not chunk:
                    break
                yield chunk
        finally:
            os.close(fd)

    response = StreamingResponse(_stream_chunks(), media_type="application/octet-stream")
    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Length"] = str(size)
    return response


@router.get("/preview")
def preview_file(
    request: Request,
    path: str = Query(...),
    username: str = Depends(get_current_user),
):
    """Stream an allowlisted media/PDF file inline with HTTP Range support.

    Uses isolated user-permission open (same as download_file) so files are
    never opened as root. Only safe inline MIME types are served; SVGs get a
    strict sandbox CSP to prevent script execution.
    """
    def _open_for_preview():
        safe = _safe_path(path)
        if safe.is_symlink():
            raise PermissionError(f"Refusing to preview through symlink: {path}")
        if not safe.is_file():
            raise FileNotFoundError(str(safe))
        if safe.stat().st_size > MAX_PREVIEW_SIZE:
            raise ValueError(f"File too large to preview. Maximum size is {MAX_PREVIEW_SIZE // (1024*1024)}MB")
        return open_download_stream(safe)

    _open_for_preview._isolated_op = ("open_download", {"path": path, "max_size": MAX_PREVIEW_SIZE})
    try:
        fd, size, filename = _run_as_user(username, _open_for_preview)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="File not found")
    except PermissionError:
        raise HTTPException(status_code=403, detail="Permission denied")
    except ValueError as e:
        raise HTTPException(status_code=413, detail=str(e))
    except OSError:
        raise HTTPException(status_code=404, detail="File not found")

    ext = os.path.splitext(filename)[1].lower()
    media_type = _INLINE_PREVIEW_MIMES.get(ext)
    if not media_type:
        guessed, _ = mimetypes.guess_type(filename)
        if guessed and (guessed.startswith("image/") or guessed.startswith("video/") or guessed.startswith("audio/")):
            media_type = guessed
        else:
            media_type = "application/octet-stream"

    range_header = request.headers.get("range", "").strip()
    start = 0
    end = size - 1 if size > 0 else 0
    status_code = 200

    if range_header and size > 0:
        match = _RANGE_RE.match(range_header)
        if not match:
            os.close(fd)
            raise HTTPException(
                status_code=416,
                detail="Invalid Range header",
                headers={"Content-Range": f"bytes */{size}"},
            )
        start_str, end_str = match.group(1), match.group(2)
        if start_str == "" and end_str == "":
            os.close(fd)
            raise HTTPException(
                status_code=416,
                detail="Invalid Range header",
                headers={"Content-Range": f"bytes */{size}"},
            )
        if start_str == "":
            suffix = int(end_str)
            start = max(size - suffix, 0)
            end = size - 1
        else:
            start = int(start_str)
            end = int(end_str) if end_str != "" else size - 1
        if start >= size or end < start:
            os.close(fd)
            raise HTTPException(
                status_code=416,
                detail="Requested range not satisfiable",
                headers={"Content-Range": f"bytes */{size}"},
            )
        end = min(end, size - 1)
        status_code = 206
        os.lseek(fd, start, os.SEEK_SET)

    content_length = (end - start + 1) if size > 0 else 0

    def _stream_range():
        remaining = content_length
        try:
            while remaining > 0:
                chunk = read_download_chunk(fd, min(_DOWNLOAD_CHUNK_SIZE, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk
        finally:
            os.close(fd)

    headers = {
        "Content-Disposition": f'inline; filename="{filename}"',
        "Accept-Ranges": "bytes",
        "Content-Length": str(content_length),
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, max-age=60",
    }
    if status_code == 206:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    if ext == ".svg":
        headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"

    return StreamingResponse(
        _stream_range(),
        status_code=status_code,
        media_type=media_type,
        headers=headers,
    )


def _unlink_quiet(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


@router.post("/zip/check")
def check_zip_download(
    body: FileZip,
    username: str = Depends(get_current_user),
):
    """Stat a selection and report its combined size before the archive is built.

    Lets the UI show the real total (a folder's per-entry sizes are not in the
    listing) and refuse an over-limit selection as a normal error message
    instead of a browser download that fails halfway.
    """
    try:
        return measure_zip_download(body.paths, username)
    except (ZipTooLargeError, ZipItemError, FileNotFoundError, PermissionError, OSError) as e:
        raise _zip_http_error(e)


@router.get("/download-zip")
def download_files_zip(
    paths: list[str] = Query(...),
    username: str = Depends(get_current_user),
):
    """Stream a ZIP of the selected files/directories (50MB combined max).

    Stateless by design: the paths come in the query string, so any worker can
    serve any request (the POST/GET pair in the UI may land on different
    gunicorn workers). The combined-size cap is re-checked here — this is the
    request that actually reads the data, so this is the one that counts.
    """
    if not paths:
        # FastAPI answers 422 for a missing ?paths=; this catches `?paths=`
        # with nothing after the "=".
        raise HTTPException(status_code=400, detail="No files selected")
    try:
        built = create_zip_download(paths, username)
    except (ZipTooLargeError, ZipItemError, FileNotFoundError, PermissionError, OSError) as e:
        raise _zip_http_error(e)

    # The temp archive is unlinked once the body has been sent (background
    # task), so nothing is left in /tmp if the client aborts mid-stream.
    return FileResponse(
        built["path"],
        media_type="application/zip",
        filename=built["filename"],
        headers={"X-Content-Type-Options": "nosniff"},
        background=BackgroundTask(_unlink_quiet, built["path"]),
    )

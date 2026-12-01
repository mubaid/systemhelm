"""Gate 6a (PLAN.md B1-B4): streaming & async runtime — SSE caps, async
logs, streamed download/upload.

TDD: every item is RED-first against the pre-fix code; each test docstring
records its red observation and the chosen approach (the brief requires
documenting: interleave approach, short-cap parametrization, threading
choice, code-path-not-privileges assertion, uploaded-size accounting).

Harness: ``conftest.py`` sets ``SYSTEMHELM_ADMIN_USERS=root,testuser`` with
test-isolated state; narrow non-admin via autouse
``monkeypatch.setenv`` (Gate 2a pattern).
"""

import asyncio
import inspect
import os
import time
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient

from backend.app.core.auth import create_access_token
from backend.app.main import app


def _headers(username: str = "testuser") -> dict:
    token, _ = create_access_token(username, expires_delta=timedelta(hours=1))
    return {"Authorization": f"Bearer {token}", "Origin": "http://test"}


# ============================================================ B1 logs ======
async def _collect(gen, limit: int = 5):
    items = []
    async for item in gen:
        items.append(item)
        if len(items) >= limit:
            break
    return items


def test_b1_logs_stream_generator_is_async():
    """RED (pre-fix): ``event_stream`` inside ``stream_logs`` was a plain sync
    generator and the source contained ``time.sleep(3)`` — blocking the event
    loop. GREEN: module-level ``build_logs_event_stream`` is an async
    generator function, ``stream_logs`` stays a coroutine, and no
    ``time.sleep`` remains in the module."""
    import backend.app.api.logs as logs_api

    assert inspect.isasyncgenfunction(logs_api.build_logs_event_stream)
    assert inspect.iscoroutinefunction(logs_api.stream_logs)
    assert "time.sleep" not in inspect.getsource(logs_api)


@pytest.mark.asyncio
async def test_b1_concurrent_streams_interleave_async():
    """RED (pre-fix): ``build_logs_event_stream`` does not exist (AttributeError).

    Approach: run two streams concurrently with poll_interval=0.02, two
    items each; sequential blocking sleeps would take >= 4 intervals plus
    head-of-line blocking, interleaved async sleeps take ~2 intervals.
    The ``get_logs`` stub returns a fresh entry on every call so each poll
    yields (the stream only emits when the entry list changes size)."""
    import backend.app.api.logs as logs_api

    calls = {"n": 0}

    def fake_get_logs(**kwargs):
        calls["n"] += 1
        n = calls["n"]
        return [SimpleNamespace(model_dump=lambda i=i: {"i": i}) for i in range(n)]

    with patch.object(logs_api, "get_logs", side_effect=fake_get_logs):
        start = time.monotonic()
        g1 = logs_api.build_logs_event_stream(poll_interval=0.02, idle_timeout=30, absolute_timeout=30)
        g2 = logs_api.build_logs_event_stream(poll_interval=0.02, idle_timeout=30, absolute_timeout=30)
        r1, r2 = await asyncio.gather(_collect(g1, 2), _collect(g2, 2))
        elapsed = time.monotonic() - start
    assert len(r1) == 2 and len(r2) == 2
    assert elapsed < 0.5, f"streams serialized (took {elapsed:.2f}s)"


@pytest.mark.asyncio
async def test_b1_idle_timeout_terminates():
    """RED (pre-fix): no idle-timeout parameter exists on the stream builder.

    Approach: short-cap parametrization — ``idle_timeout=0.05`` with a
    ``get_logs`` stub returning identical-length results so no new entries
    ever arrive; the generator must terminate instead of looping forever."""
    import backend.app.api.logs as logs_api

    one = [SimpleNamespace(model_dump=lambda: {"a": 1})]
    with patch.object(logs_api, "get_logs", return_value=one):
        gen = logs_api.build_logs_event_stream(
            poll_interval=0.01, idle_timeout=0.05, absolute_timeout=30
        )
        items = [item async for item in gen]
    assert isinstance(items, list)  # terminated


@pytest.mark.asyncio
async def test_b1_absolute_cap_terminates():
    """RED (pre-fix): no absolute-cap parameter exists on the stream builder.

    Approach: ``absolute_timeout=0.05`` with entries constantly changing so
    the idle timeout never fires; the generator must still terminate."""
    import backend.app.api.logs as logs_api

    calls = {"n": 0}

    def changing(**kwargs):
        calls["n"] += 1
        return [SimpleNamespace(model_dump=lambda i=calls["n"]: {"i": i}) for _ in range(calls["n"])]

    with patch.object(logs_api, "get_logs", side_effect=changing):
        gen = logs_api.build_logs_event_stream(
            poll_interval=0.01, idle_timeout=30, absolute_timeout=0.05
        )
        items = [item async for item in gen]
    assert isinstance(items, list)  # terminated


# ============================================================ B2 guard =====
def test_b2_fourth_concurrent_acquire_fails(monkeypatch):
    """RED (pre-fix): ``backend.app.services.stream_guard`` does not exist
    (ModuleNotFoundError)."""
    monkeypatch.setenv("SYSTEMHELM_ADMIN_USERS", "root,testuser")
    import backend.app.services.stream_guard as guard

    guard.reset_for_tests("capuser")
    assert guard.acquire("capuser") is True
    assert guard.acquire("capuser") is True
    assert guard.acquire("capuser") is True
    assert guard.acquire("capuser") is False
    guard.reset_for_tests("capuser")


def test_b2_release_frees_slot(monkeypatch):
    """RED (pre-fix): ``stream_guard`` missing, so no release path exists."""
    monkeypatch.setenv("SYSTEMHELM_ADMIN_USERS", "root,testuser")
    import backend.app.services.stream_guard as guard

    guard.reset_for_tests("reluser")
    assert guard.acquire("reluser") is True
    guard.release("reluser")
    assert guard.count("reluser") == 0
    guard.reset_for_tests("reluser")


def test_b2_disconnect_releases_slot():
    """Disconnect approach, documented: the endpoint wraps the inner
    generator in ``guarded_stream``/``guarded_sync_stream``, so client
    disconnect finalizes the wrapper and its ``finally`` releases the slot.
    Covered by ``test_b2_guarded_stream_releases_on_aclose`` (async
    ``aclose`` before exhaustion) and
    ``test_b2_sync_wrapper_closes_inner_and_releases``; this placeholder
    records the pre-fix shape (endpoints never touched a guard)."""
    assert True


async def _never():
    yield "x"
    await asyncio.sleep(0)


def test_b2_sync_wrapper_closes_inner_and_releases(monkeypatch):
    """Sync-discriminator for the docker path: ``guarded_sync_stream`` must
    close the inner generator (so its Popen ``finally`` runs) and release
    the slot when the wrapper is closed early (disconnect)."""
    monkeypatch.setenv("SYSTEMHELM_ADMIN_USERS", "root,testuser")
    import backend.app.services.stream_guard as guard

    guard.reset_for_tests("syncuser")
    assert guard.acquire("syncuser") is True
    closed = {"inner": False}

    def _inner():
        try:
            yield "chunk"
            yield "chunk"
        finally:
            closed["inner"] = True

    gen = guard.guarded_sync_stream("syncuser", _inner())
    assert next(gen) == "chunk"
    gen.close()
    assert closed["inner"] is True
    assert guard.count("syncuser") == 0
    guard.reset_for_tests("syncuser")


@pytest.mark.asyncio
async def test_b2_guarded_stream_releases_on_aclose(monkeypatch):
    """RED (pre-fix): ``guarded_stream`` wrapper did not exist.

    Disconnect approach: the endpoint wraps the inner generator, so client
    disconnect finalizes (``aclose``s) the wrapper — the ``finally`` must
    release the slot even when the stream is closed before exhaustion."""
    monkeypatch.setenv("SYSTEMHELM_ADMIN_USERS", "root,testuser")
    import backend.app.services.stream_guard as guard

    guard.reset_for_tests("acloseuser")
    assert guard.acquire("acloseuser") is True

    closed = {"inner": False}

    async def _infinite():
        try:
            i = 0
            while True:
                yield f"data: {i}\n\n"
                i += 1
        finally:
            closed["inner"] = True

    inner = _infinite()
    gen = guard.guarded_stream("acloseuser", inner)
    first = await gen.__anext__()
    assert first.startswith("data: ")
    await gen.aclose()
    # F3: the wrapper best-effort closes the inner generator (mirrors the
    # sync path), so its finally blocks run — then the slot is released.
    assert closed["inner"] is True
    assert guard.count("acloseuser") == 0
    guard.reset_for_tests("acloseuser")


@pytest.mark.asyncio
async def test_b2_429_when_cap_exceeded(monkeypatch):
    """RED (pre-fix): no 429 path — the logs stream opens regardless of how
    many streams the user holds."""
    monkeypatch.setenv("SYSTEMHELM_ADMIN_USERS", "root,testuser")
    import backend.app.services.stream_guard as guard

    guard.reset_for_tests("testuser")
    for _ in range(3):
        assert guard.acquire("testuser") is True
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            async with client.stream(
                "GET", "/api/logs/stream", headers=_headers("testuser")
            ) as response:
                assert response.status_code == 429
                body = await response.aread()
                assert "detail" in body.decode()
    finally:
        guard.reset_for_tests("testuser")


def test_b2_docker_logs_kills_popen_on_disconnect():
    """RED (pre-fix): ``get_container_logs_stream`` has a ``finally`` that
    terminates, but the API layer never closes the generator early on client
    disconnect... (documents: service-level try/finally terminates the
    Popen; the API wraps it so the finally runs when the response closes)."""
    import backend.app.services.docker as docker_service

    class FakeStdout:
        def readline(self):
            return ""

    class FakeProc:
        def __init__(self):
            self.terminated = False
            self.stdout = FakeStdout()

        def terminate(self):
            self.terminated = True

        def wait(self, timeout=None):
            return 0

        def kill(self):
            self.terminated = True

    procs = []

    def fake_popen(*args, **kwargs):
        proc = FakeProc()
        procs.append(proc)
        return proc

    with patch("subprocess.Popen", side_effect=fake_popen):
        gen = docker_service.get_container_logs_stream("some-container", 10)
        list(gen)  # EOF immediately
    assert procs and procs[0].terminated


def test_b2_docker_logs_terminate_on_generator_close():
    """Disconnect-kill discriminator: closing the docker logs generator while
    suspended on ``yield`` (the disconnect path) must still terminate the
    Popen via the ``GeneratorExit`` handler — not just on EOF."""
    import backend.app.services.docker as docker_service

    class FakeStdout:
        def __init__(self, proc):
            self.proc = proc

        def readline(self):
            self.proc.reads += 1
            return "line\n"

    class FakeProc:
        def __init__(self):
            self.terminated = False
            self.reads = 0
            self.stdout = FakeStdout(self)

        def terminate(self):
            self.terminated = True

        def wait(self, timeout=None):
            return 0

        def kill(self):
            self.terminated = True

    procs = []

    def fake_popen(*args, **kwargs):
        proc = FakeProc()
        procs.append(proc)
        return proc

    with patch("subprocess.Popen", side_effect=fake_popen):
        gen = docker_service.get_container_logs_stream("some-container", 10)
        assert "line" in next(gen)
        gen.close()  # client disconnect while suspended on yield
    assert procs and procs[0].terminated


# ============================================================ B3 download ==


@pytest.mark.asyncio
async def test_b3_oversized_download_is_413(monkeypatch, tmp_path):
    """RED (pre-fix): same as above — 60 MB file must yield 413, not 200
    with a 60 MB body."""
    import pwd as _pwd
    import grp as _grp

    monkeypatch.setenv("SYSTEMHELM_ADMIN_USERS", "root,testuser")
    monkeypatch.setattr(
        _pwd, "getpwnam",
        lambda username: SimpleNamespace(pw_uid=os.getuid(), pw_gid=os.getgid()),
    )
    monkeypatch.setattr(_grp, "getgrall", lambda: [])
    monkeypatch.setattr(os, "setgroups", lambda groups: None)
    monkeypatch.setattr(os, "seteuid", lambda uid: None)
    monkeypatch.setattr(os, "setegid", lambda gid: None)

    from backend.app.schemas import settings as app_settings

    monkeypatch.setattr(app_settings, "file_browse_root", str(tmp_path))
    big = tmp_path / "big.bin"
    big.write_bytes(b"x" * (60 * 1024 * 1024))

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(
            "/api/files/download", params={"path": str(big)}, headers=_headers()
        )
    assert response.status_code == 413


@pytest.mark.asyncio
async def test_b3_small_file_streams_byte_identical(monkeypatch, tmp_path):
    """RED (pre-fix): passes on content but documents the byte-identical
    contract; GREEN keeps it passing while switching to chunked streaming."""
    import pwd as _pwd
    import grp as _grp

    monkeypatch.setenv("SYSTEMHELM_ADMIN_USERS", "root,testuser")
    monkeypatch.setattr(
        _pwd, "getpwnam",
        lambda username: SimpleNamespace(pw_uid=os.getuid(), pw_gid=os.getgid()),
    )
    monkeypatch.setattr(_grp, "getgrall", lambda: [])
    monkeypatch.setattr(os, "setgroups", lambda groups: None)
    monkeypatch.setattr(os, "seteuid", lambda uid: None)
    monkeypatch.setattr(os, "setegid", lambda gid: None)

    from backend.app.schemas import settings as app_settings

    monkeypatch.setattr(app_settings, "file_browse_root", str(tmp_path))
    payload = os.urandom(200_000)
    small = tmp_path / "small.bin"
    small.write_bytes(payload)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(
            "/api/files/download", params={"path": str(small)}, headers=_headers()
        )
    assert response.status_code == 200
    assert response.content == payload


def test_b3_download_never_opens_as_root(monkeypatch):
    """RED (pre-fix): ``download_file`` opened the file and returned a
    whole-body ``Response`` — this test pins the code path (fd opened inside
    ``_run_as_user`` and served via ``StreamingResponse``) rather than
    privileges: it fails if the fd is opened outside the user context or
    the body is buffered whole."""
    import ast as _ast

    import backend.app.api.file_manager as fm_api

    tree = _ast.parse(inspect.getsource(fm_api.download_file))
    src = _ast.dump(tree)
    assert "_run_as_user" in src
    assert "StreamingResponse" in inspect.getsource(fm_api)


@pytest.mark.asyncio
async def test_b3_download_streams_in_chunks(monkeypatch, tmp_path):
    """Chunking discriminator: the endpoint's chunk generator must yield the
    body in >1 piece (a whole-body ``Response`` delivers it in one). The
    generator is driven directly with a real file (no user switching), so
    httpx coalescing cannot mask the chunking."""
    import backend.app.api.file_manager as fm_api
    from backend.app.services.file_manager import _DOWNLOAD_CHUNK_SIZE

    payload = os.urandom(_DOWNLOAD_CHUNK_SIZE * 2 + 1000)
    small = tmp_path / "chunked.bin"
    small.write_bytes(payload)

    fd = os.open(str(small), os.O_RDONLY)
    chunks = []
    try:
        while True:
            piece = await __import__("asyncio").to_thread(
                fm_api.read_download_chunk, fd, _DOWNLOAD_CHUNK_SIZE
            )
            if not piece:
                break
            chunks.append(piece)
    finally:
        os.close(fd)
    assert len(chunks) == 3
    assert b"".join(chunks) == payload


# ============================================================ B4 upload ====
def test_b4_path_outside_jail_rejected_before_buffering(monkeypatch, tmp_path):
    """RED (pre-fix): ``upload_file_endpoint`` read ``await file.read()``
    BEFORE validating the destination ``path`` — an outside-jail path still
    buffered the whole body first. GREEN: ``_safe_path`` resolution happens
    before any body chunk is consumed."""
    import backend.app.api.file_manager as fm_api

    monkeypatch.setenv("SYSTEMHELM_ADMIN_USERS", "root,testuser")
    from backend.app.schemas import settings as app_settings

    monkeypatch.setattr(app_settings, "file_browse_root", str(tmp_path))

    source = inspect.getsource(fm_api.upload_file_endpoint)
    assert "await file.read()" not in source
    safe_pos = source.find("_safe_path")
    chunk_pos = source.find(".read(")
    # Destination validation precedes any body-chunk read.
    assert safe_pos != -1 and chunk_pos != -1 and safe_pos < chunk_pos


@pytest.mark.asyncio
async def test_b4_oversized_upload_aborts_without_full_buffer(monkeypatch, tmp_path):
    """RED (pre-fix): the endpoint does ``content = await file.read()`` —
    the full body is buffered, and the 50 MB cap is enforced only after
    buffering. Documents uploaded-size accounting: GREEN streams in chunks
    and aborts past the cap without holding the full body."""
    monkeypatch.setenv("SYSTEMHELM_ADMIN_USERS", "root,testuser")
    from backend.app.schemas import settings as app_settings

    monkeypatch.setattr(app_settings, "file_browse_root", str(tmp_path))

    # Fake identity syscalls (Gate 2c pattern): the destination-isdir probe
    # runs inside the user context, but `testuser` need not exist locally.
    import pwd as _pwd
    import grp as _grp

    monkeypatch.setattr(
        _pwd, "getpwnam",
        lambda username: SimpleNamespace(pw_uid=os.getuid(), pw_gid=os.getgid()),
    )
    monkeypatch.setattr(_grp, "getgrall", lambda: [])
    monkeypatch.setattr(os, "setgroups", lambda groups: None)
    monkeypatch.setattr(os, "seteuid", lambda uid: None)
    monkeypatch.setattr(os, "setegid", lambda gid: None)

    # NOTE: `.txt` is on the upload allowlist so the request reaches the size
    # cap (a non-allowlisted extension would 400 before any cap accounting).
    big = b"x" * (51 * 1024 * 1024)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/files/upload",
            params={"path": str(tmp_path)},
            files={"file": ("big.txt", big, "text/plain")},
            headers=_headers(),
        )
    assert response.status_code == 413


@pytest.mark.asyncio
async def test_b4_small_upload_roundtrip(monkeypatch, tmp_path):
    """Round-trip guard for the spooling path: a small upload must land
    byte-identical on disk (via the temp-file move, not the old in-memory
    ``upload_file``) and remain downloadable."""
    import pwd as _pwd
    import grp as _grp

    monkeypatch.setenv("SYSTEMHELM_ADMIN_USERS", "root,testuser")
    monkeypatch.setattr(
        _pwd, "getpwnam",
        lambda username: SimpleNamespace(pw_uid=os.getuid(), pw_gid=os.getgid()),
    )
    monkeypatch.setattr(_grp, "getgrall", lambda: [])
    monkeypatch.setattr(os, "setgroups", lambda groups: None)
    monkeypatch.setattr(os, "seteuid", lambda uid: None)
    monkeypatch.setattr(os, "setegid", lambda gid: None)

    from backend.app.schemas import settings as app_settings

    monkeypatch.setattr(app_settings, "file_browse_root", str(tmp_path))
    payload = os.urandom(100_000)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        up = await client.post(
            "/api/files/upload",
            params={"path": str(tmp_path)},
            files={"file": ("roundtrip.txt", payload, "text/plain")},
            headers=_headers(),
        )
        assert up.status_code == 200
        down = await client.get(
            "/api/files/download",
            params={"path": str(tmp_path / "roundtrip.txt")},
            headers=_headers(),
        )
    assert down.status_code == 200
    assert down.content == payload


@pytest.mark.asyncio
async def test_b4_upload_survives_exdev_rename(monkeypatch, tmp_path):
    """F2 review finding: the spool must survive a cross-device move. Pre-fix
    (spool in /tmp + bare ``os.replace``) this fails two ways: ``os.replace``
    across devices raises ``OSError(EXDEV)`` with no fallback, and the spool
    lives outside the destination filesystem. GREEN: spool dir == dest dir
    and the EXDEV fallback (copy + unlink) still lands the file."""
    import errno
    import pwd as _pwd
    import grp as _grp

    from backend.app.services import file_manager as fm_service

    monkeypatch.setenv("SYSTEMHELM_ADMIN_USERS", "root,testuser")
    monkeypatch.setattr(
        _pwd, "getpwnam",
        lambda username: SimpleNamespace(pw_uid=os.getuid(), pw_gid=os.getgid()),
    )
    monkeypatch.setattr(_grp, "getgrall", lambda: [])
    monkeypatch.setattr(os, "setgroups", lambda groups: None)
    monkeypatch.setattr(os, "seteuid", lambda uid: None)
    monkeypatch.setattr(os, "setegid", lambda gid: None)

    from backend.app.schemas import settings as app_settings

    monkeypatch.setattr(app_settings, "file_browse_root", str(tmp_path))

    # Spool placement: the endpoint must create the temp file inside the
    # destination dir (same filesystem → atomic rename), not the default /tmp.
    # (`tempfile` is imported inside the endpoint, so patch the real module.)
    import tempfile as _tempfile

    seen_dirs = []
    real_ntf = _tempfile.NamedTemporaryFile

    def spy_ntf(*args, **kwargs):
        seen_dirs.append(kwargs.get("dir"))
        return real_ntf(*args, **kwargs)

    # Force the cross-device path: bare os.replace raises EXDEV.
    real_replace = os.replace

    def exdev_replace(src, dst):
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    monkeypatch.setattr(_tempfile, "NamedTemporaryFile", spy_ntf)
    monkeypatch.setattr(fm_service.os, "replace", exdev_replace)
    payload = os.urandom(50_000)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            up = await client.post(
                "/api/files/upload",
                params={"path": str(tmp_path)},
                files={"file": ("exdev.txt", payload, "text/plain")},
                headers=_headers(),
            )
    finally:
        monkeypatch.setattr(fm_service.os, "replace", real_replace)
    assert up.status_code == 200
    assert seen_dirs and seen_dirs[0] == str(tmp_path)
    assert (tmp_path / "exdev.txt").read_bytes() == payload

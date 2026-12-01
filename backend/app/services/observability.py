"""Structured JSON logging, request correlation, and multi-worker operational metrics.

Emits single-line JSON records to stderr (captured by journald under systemd)
and aggregates operational counters + latency histograms across Gunicorn workers
in `state_db.metrics_counters`, exposed via `/api/metrics` (JSON) and
`/api/metrics/prometheus` (Prometheus text exposition format).
"""

from __future__ import annotations

import contextvars
import json
import logging
import sqlite3
import sys
import threading
import time
from datetime import datetime, timezone
from typing import Any

request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="")

_JSON_LOG = logging.getLogger("systemhelm.events")
if not _JSON_LOG.handlers:
    _handler = logging.StreamHandler(sys.stderr)
    _handler.setFormatter(logging.Formatter("%(message)s"))
    _JSON_LOG.addHandler(_handler)
_JSON_LOG.setLevel(logging.INFO)
_JSON_LOG.propagate = False

# Latency histogram upper bounds in milliseconds (Prometheus-style cumulative buckets).
LATENCY_BUCKETS_MS: tuple[int, ...] = (50, 100, 250, 500, 1000, 2500, 5000)


class MetricsRegistry:
    """Multi-worker aggregated operational counters and latency histograms."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._started_at: float = time.time()
        self._unsynced_fallback: dict[str, float] = {}

    def _increment_many(self, deltas: dict[str, float]) -> None:
        """Atomically add *deltas* into shared SQLite metrics_counters."""
        try:
            from backend.app.services import state_db

            with state_db.write_tx() as conn:
                conn.executemany(
                    "INSERT INTO metrics_counters (name, value) VALUES (?, ?) "
                    "ON CONFLICT(name) DO UPDATE SET value = value + excluded.value",
                    [(k, float(v)) for k, v in deltas.items()],
                )
        except (OSError, sqlite3.Error):
            # Retain unsynced deltas in memory when the DB is unavailable.
            with self._lock:
                for k, v in deltas.items():
                    self._unsynced_fallback[k] = self._unsynced_fallback.get(k, 0.0) + float(v)

    def _read_all(self) -> dict[str, float]:
        merged: dict[str, float] = {}
        try:
            from backend.app.services import state_db

            with state_db.read_conn() as conn:
                rows = conn.execute("SELECT name, value FROM metrics_counters").fetchall()
                for r in rows:
                    merged[str(r["name"])] = float(r["value"])
        except (OSError, sqlite3.Error):
            pass
        with self._lock:
            for k, v in self._unsynced_fallback.items():
                merged[k] = merged.get(k, 0.0) + v
        return merged

    def record_request(self, status_code: int, duration_ms: float) -> None:
        status_class = f"{status_code // 100}xx"
        deltas: dict[str, float] = {
            "requests_total": 1.0,
            f"status_class_{status_class}": 1.0,
            "request_duration_ms_sum": float(duration_ms),
            "request_duration_ms_count": 1.0,
        }
        if status_code == 429:
            deltas["rate_limited_429_total"] = 1.0
        if status_code >= 500:
            deltas["errors_5xx_total"] = 1.0
        for bound in LATENCY_BUCKETS_MS:
            if duration_ms <= bound:
                deltas[f"request_duration_ms_bucket_{bound}"] = 1.0
        deltas["request_duration_ms_bucket_inf"] = 1.0
        self._increment_many(deltas)

    def record_state_error(self, component: str) -> None:
        self._increment_many({f"state_error_{component}": 1.0})

    def record_stream_rejection(self) -> None:
        self._increment_many({"stream_guard_rejections_total": 1.0})

    def record_subprocess_timeout(self, subsystem: str) -> None:
        self._increment_many({
            "subprocess_timeouts_total": 1.0,
            f"subprocess_timeout_{subsystem}": 1.0,
        })

    def record_job_event(self, outcome: str) -> None:
        if outcome in ("failed", "timeout", "dead_letter"):
            self._increment_many({f"job_{outcome}_total": 1.0})

    def snapshot(self) -> dict[str, Any]:
        raw = self._read_all()
        total = int(raw.get("requests_total", 0))
        dur_count = raw.get("request_duration_ms_count", 0.0)
        dur_sum = raw.get("request_duration_ms_sum", 0.0)
        avg_ms = round(dur_sum / dur_count, 2) if dur_count else 0.0

        status_classes = {
            k.removeprefix("status_class_"): int(v)
            for k, v in raw.items()
            if k.startswith("status_class_")
        }
        state_errors = {
            k.removeprefix("state_error_"): int(v)
            for k, v in raw.items()
            if k.startswith("state_error_")
        }
        buckets = {
            f"le_{b}ms": int(raw.get(f"request_duration_ms_bucket_{b}", 0))
            for b in LATENCY_BUCKETS_MS
        }
        buckets["le_inf"] = int(raw.get("request_duration_ms_bucket_inf", 0))

        return {
            "uptime_seconds": round(time.time() - self._started_at, 1),
            "requests_total": total,
            "responses_by_class": status_classes,
            "rate_limited_429_total": int(raw.get("rate_limited_429_total", 0)),
            "errors_5xx_total": int(raw.get("errors_5xx_total", 0)),
            "stream_guard_rejections_total": int(raw.get("stream_guard_rejections_total", 0)),
            "subprocess_timeouts_total": int(raw.get("subprocess_timeouts_total", 0)),
            "job_failures_total": int(raw.get("job_failed_total", 0)),
            "job_dead_letters_total": int(raw.get("job_dead_letter_total", 0)),
            "request_duration_ms_avg": avg_ms,
            "request_duration_ms_buckets": buckets,
            "state_errors": state_errors,
        }

    def render_prometheus(
        self,
        *,
        active_sse_streams: int = 0,
        active_terminal_sessions: int = 0,
    ) -> str:
        """Render aggregated multi-worker metrics in Prometheus text exposition format."""
        raw = self._read_all()
        lines: list[str] = [
            "# HELP systemhelm_requests_total Total HTTP requests handled across all workers.",
            "# TYPE systemhelm_requests_total counter",
            f"systemhelm_requests_total {int(raw.get('requests_total', 0))}",
            "# HELP systemhelm_rate_limited_429_total Total HTTP 429 rate-limited responses.",
            "# TYPE systemhelm_rate_limited_429_total counter",
            f"systemhelm_rate_limited_429_total {int(raw.get('rate_limited_429_total', 0))}",
            "# HELP systemhelm_errors_5xx_total Total HTTP 5xx server error responses.",
            "# TYPE systemhelm_errors_5xx_total counter",
            f"systemhelm_errors_5xx_total {int(raw.get('errors_5xx_total', 0))}",
            "# HELP systemhelm_stream_guard_rejections_total Total SSE connections rejected by stream_guard.",
            "# TYPE systemhelm_stream_guard_rejections_total counter",
            f"systemhelm_stream_guard_rejections_total {int(raw.get('stream_guard_rejections_total', 0))}",
            "# HELP systemhelm_subprocess_timeouts_total Total subprocess timeouts across apt/docker/upgrade.",
            "# TYPE systemhelm_subprocess_timeouts_total counter",
            f"systemhelm_subprocess_timeouts_total {int(raw.get('subprocess_timeouts_total', 0))}",
            "# HELP systemhelm_job_dead_letters_total Total background jobs marked stalled or abnormally dead.",
            "# TYPE systemhelm_job_dead_letters_total counter",
            f"systemhelm_job_dead_letters_total {int(raw.get('job_dead_letter_total', 0))}",
            "# HELP systemhelm_active_sse_streams Currently open SSE streams across all workers.",
            "# TYPE systemhelm_active_sse_streams gauge",
            f"systemhelm_active_sse_streams {active_sse_streams}",
            "# HELP systemhelm_active_terminal_sessions Currently open WebSocket terminal sessions across all workers.",
            "# TYPE systemhelm_active_terminal_sessions gauge",
            f"systemhelm_active_terminal_sessions {active_terminal_sessions}",
            "# HELP systemhelm_request_duration_ms HTTP request latency histogram in milliseconds.",
            "# TYPE systemhelm_request_duration_ms histogram",
        ]
        for bound in LATENCY_BUCKETS_MS:
            cnt = int(raw.get(f"request_duration_ms_bucket_{bound}", 0))
            lines.append(f'systemhelm_request_duration_ms_bucket{{le="{bound}"}} {cnt}')
        lines.append(
            f'systemhelm_request_duration_ms_bucket{{le="+Inf"}} {int(raw.get("request_duration_ms_bucket_inf", 0))}'
        )
        lines.append(f"systemhelm_request_duration_ms_sum {round(raw.get('request_duration_ms_sum', 0.0), 2)}")
        lines.append(f"systemhelm_request_duration_ms_count {int(raw.get('request_duration_ms_count', 0))}")

        state_err_items = sorted(
            (k.removeprefix("state_error_"), int(v))
            for k, v in raw.items()
            if k.startswith("state_error_")
        )
        if state_err_items:
            lines.append("# HELP systemhelm_state_errors_total State store errors by component.")
            lines.append("# TYPE systemhelm_state_errors_total counter")
            for comp, cnt in state_err_items:
                lines.append(f'systemhelm_state_errors_total{{component="{comp}"}} {cnt}')

        return "\n".join(lines) + "\n"

    def reset_for_tests(self) -> None:
        with self._lock:
            self._unsynced_fallback.clear()
        try:
            from backend.app.services import state_db

            with state_db.write_tx() as conn:
                conn.execute("DELETE FROM metrics_counters")
        except (OSError, sqlite3.Error):
            pass


metrics = MetricsRegistry()


def emit_event(event: str, level: str = "INFO", **fields: Any) -> None:
    """Emit a single-line structured JSON event to journald/stderr."""
    record: dict[str, Any] = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "level": level.upper(),
        "event": event,
    }
    req_id = fields.pop("request_id", None) or request_id_var.get("")
    if req_id:
        record["request_id"] = req_id
    record.update(fields)
    line = json.dumps(record, default=str, separators=(",", ":"))
    lvl = getattr(logging, level.upper(), logging.INFO)
    _JSON_LOG.log(lvl, line)

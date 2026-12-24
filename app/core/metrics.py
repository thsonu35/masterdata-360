"""In-process Prometheus metrics, dependency-free.

A full client library is overkill for the three signals an operator
needs from this service -- how many requests, how slow, how many in
flight -- and hand-rolling the text exposition format keeps the
runtime dependency list (and image) unchanged.  The format is the
standard Prometheus one, so any scraper works:

    # HELP http_requests_total Total HTTP requests by method, route and status.
    # TYPE http_requests_total counter
    http_requests_total{method="GET",path="/ready",status="200"} 42

Cardinality is bounded by labelling with the *route template*
(``/api/v1/ingestion/{ingestion_id}``), never the concrete URL, so
record IDs cannot explode the series count.  Unmatched URLs share a
single ``unmatched`` label for the same reason.

State is per-process and resets on restart, which is exactly what
Prometheus counters are designed for (``rate()`` handles resets).
With multiple uvicorn workers each process serves its own counters;
scrape per worker or aggregate with ``sum by (...)``.
"""

import threading
import time


def _escape_label(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace(
        "\n", "\\n"
    )


class MetricsRegistry:
    """Thread-safe counters/gauges with Prometheus text rendering."""

    def __init__(self):
        self._lock = threading.Lock()
        self._started = time.monotonic()
        self._requests: dict[tuple[str, str, str], int] = {}
        self._duration_sum: dict[tuple[str, str], float] = {}
        self._duration_count: dict[tuple[str, str], int] = {}
        self._in_flight = 0

    def request_started(self) -> None:
        with self._lock:
            self._in_flight += 1

    def request_finished(
        self, method: str, path: str, status: int, duration_s: float
    ) -> None:
        with self._lock:
            self._in_flight = max(0, self._in_flight - 1)
            key = (method, path, str(status))
            self._requests[key] = self._requests.get(key, 0) + 1
            duration_key = (method, path)
            self._duration_sum[duration_key] = (
                self._duration_sum.get(duration_key, 0.0) + duration_s
            )
            self._duration_count[duration_key] = (
                self._duration_count.get(duration_key, 0) + 1
            )

    def render(self) -> str:
        with self._lock:
            requests = dict(self._requests)
            duration_sum = dict(self._duration_sum)
            duration_count = dict(self._duration_count)
            in_flight = self._in_flight
        uptime = time.monotonic() - self._started

        lines = [
            "# HELP http_requests_total Total HTTP requests by "
            "method, route and status.",
            "# TYPE http_requests_total counter",
        ]
        for (method, path, status), count in sorted(requests.items()):
            lines.append(
                "http_requests_total{"
                f'method="{_escape_label(method)}",'
                f'path="{_escape_label(path)}",'
                f'status="{_escape_label(status)}"}} {count}'
            )
        lines += [
            "# HELP http_request_duration_seconds HTTP request "
            "duration summary by method and route.",
            "# TYPE http_request_duration_seconds summary",
        ]
        for (method, path), total in sorted(duration_sum.items()):
            labels = (
                f'method="{_escape_label(method)}",'
                f'path="{_escape_label(path)}"'
            )
            lines.append(
                f"http_request_duration_seconds_sum{{{labels}}} "
                f"{total:.6f}"
            )
            lines.append(
                f"http_request_duration_seconds_count{{{labels}}} "
                f"{duration_count[(method, path)]}"
            )
        lines += [
            "# HELP http_requests_in_flight HTTP requests currently "
            "being served.",
            "# TYPE http_requests_in_flight gauge",
            f"http_requests_in_flight {in_flight}",
            "# HELP process_uptime_seconds Seconds since the metrics "
            "registry was created (process start).",
            "# TYPE process_uptime_seconds gauge",
            f"process_uptime_seconds {uptime:.3f}",
        ]
        return "\n".join(lines) + "\n"


# One registry per process; the middleware writes, /metrics reads.
registry = MetricsRegistry()

"""Thread-safe runtime telemetry tracker for Cloud V2."""

from __future__ import annotations

from collections import deque
import statistics
import threading
from typing import Deque, Dict


class TelemetryTracker:
    """Tracks raw_llm_rate, ttft_p50_ms, abstain_rate, and request counters."""

    def __init__(self, maxlen: int = 200) -> None:
        self._lock = threading.Lock()
        self._ttft_samples: Deque[float] = deque(maxlen=maxlen)
        self._chat_total = 0
        self._raw_llm_success = 0
        self._abstain_count = 0
        self._search_total = 0

    def record_chat(self, *, raw_llm_used: bool, ttft_ms: float | None, abstained: bool) -> None:
        with self._lock:
            self._chat_total += 1
            if raw_llm_used:
                self._raw_llm_success += 1
            if abstained:
                self._abstain_count += 1
            if ttft_ms is not None and ttft_ms >= 0:
                self._ttft_samples.append(float(ttft_ms))

    def record_search(self) -> None:
        with self._lock:
            self._search_total += 1

    def snapshot(self) -> Dict[str, object]:
        with self._lock:
            non_abstained = self._chat_total - self._abstain_count
            raw_rate = (self._raw_llm_success / non_abstained) if non_abstained > 0 else 1.0
            abstain_rate = (self._abstain_count / self._chat_total) if self._chat_total > 0 else 0.0
            ttft_p50 = (
                round(float(statistics.median(self._ttft_samples)), 2)
                if self._ttft_samples
                else 0.0
            )
            return {
                "total_chat_requests": self._chat_total,
                "total_search_requests": self._search_total,
                "raw_llm_rate": round(raw_rate, 4),
                "abstain_rate": round(abstain_rate, 4),
                "ttft_p50_ms": ttft_p50,
            }

"""Concurrency-safe KV storage wrapper (per-key RLock + optimistic CAS _version)."""
from __future__ import annotations

import copy
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional, Tuple


class AtomicKVStore:
    """Wraps modal.Dict / in-memory dict with parallel reads, TTL caches, and CAS updates."""

    def __init__(self, config_store: Any, users_store: Any, stats_store: Any) -> None:
        self.config_store = config_store
        self.users_store = users_store
        self.stats_store = stats_store
        self.executor = ThreadPoolExecutor(max_workers=12)

        self._lock = threading.RLock()
        self._key_locks: Dict[Tuple[str, str], threading.RLock] = {}

        self.cfg_cache: Optional[Dict[str, Any]] = None
        self.cfg_cache_ts: float = 0.0
        self.users_cache: Optional[List[Dict[str, Any]]] = None
        self.users_cache_ts: float = 0.0
        self.series_cache: Optional[List[Dict[str, Any]]] = None
        self.series_cache_ts: float = 0.0

    def key_lock(self, namespace: str, key: str) -> threading.RLock:
        k = (namespace, key)
        with self._lock:
            lk = self._key_locks.get(k)
            if lk is None:
                lk = threading.RLock()
                self._key_locks[k] = lk
            return lk

    def get(self, store: Any, key: str, default: Any = None) -> Any:
        try:
            return store[key]
        except KeyError:
            return default

    def set(self, store: Any, key: str, val: Any) -> None:
        store[key] = val
        with self._lock:
            if store is self.users_store:
                self.users_cache = None
            elif store is self.stats_store and (
                key.startswith("day:") or key in ("recent_errors", "recent_txns", "model_usage")
            ):
                self.series_cache = None

    def keys(self, store: Any) -> List[str]:
        return list(store.keys())

    def parallel_get(self, store: Any, keys: List[str], default: Any = None) -> Dict[str, Any]:
        if not keys:
            return {}
        if isinstance(store, dict):
            return {k: store.get(k, default) for k in keys}
        futs = {k: self.executor.submit(self.get, store, k, default) for k in keys}
        out: Dict[str, Any] = {}
        for k, fut in futs.items():
            try:
                out[k] = fut.result()
            except Exception:
                out[k] = default
        return out

    def atomic_update(
        self,
        store: Any,
        namespace: str,
        key: str,
        mutator: Callable[[Any], Any],
        default_factory: Optional[Callable[[], Any]] = None,
        max_retries: int = 4,
    ) -> Any:
        """Read-modify-write under per-key RLock + optimistic _version CAS check."""
        lk = self.key_lock(namespace, key)
        with lk:
            last_result = None
            for attempt in range(max_retries):
                raw = self.get(store, key, None)
                if raw is None:
                    if default_factory is None:
                        return mutator(None)
                    current = default_factory()
                    expected_ver = None
                else:
                    current = copy.deepcopy(raw)
                    expected_ver = current.get("_version", 0) if isinstance(current, dict) else None

                updated = mutator(current)
                if isinstance(updated, dict):
                    next_ver = (int(expected_ver) if expected_ver is not None else 0) + 1
                    updated["_version"] = next_ver

                # Re-verify before commit in case another container bumped _version externally.
                if expected_ver is not None and not isinstance(store, dict):
                    latest = self.get(store, key, None)
                    latest_ver = latest.get("_version", 0) if isinstance(latest, dict) else None
                    if latest_ver != expected_ver and attempt < max_retries - 1:
                        continue

                self.set(store, key, updated)
                last_result = updated
                break
            return last_result

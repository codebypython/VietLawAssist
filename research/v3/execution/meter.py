"""E04 CPU rehearsal. No provider credentials, authority or GPU calls.

Amounts are USD, time points are Unix seconds. Budget is an injected fixture,
never an approval. The caller must verify signatures, rights, release chains,
provider status and live meters independently before any real job.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, dataclass
import json
import math
import os
from pathlib import Path
import re
import uuid


class Denied(ValueError):
    """A precondition is missing or unsafe."""


@dataclass(frozen=True)
class Run:
    run_id: str
    owner: str
    provider: str
    gpu: str
    purpose: str
    digest: str
    devices: int
    estimate_hours: float
    estimate_usd: float


@dataclass(frozen=True)
class Budget:
    run: Run
    start: int
    expires: int
    max_hours: float
    max_usd: float


@dataclass(frozen=True)
class Usage:
    observed: int
    hours: float
    spent: float
    remaining: float
    peak_vram_fraction: float
    scratch_gib: float
    disk_gib: float
    stopped: bool = False
    revoked: bool = False


def _check(ok, reason):
    if not ok:
        raise Denied(reason)


def _valid(*values):
    return all(type(x) in (int, float) and 0 <= x <= 1e15 and math.isfinite(x)
               for x in values)


def admit(job: Run, budget: Budget, usage: Usage, now: int, *, opening=True):
    """Check a simulated allocation or heartbeat. Never refresh an expired grant."""
    _check(isinstance(job, Run) and isinstance(budget, Budget) and isinstance(usage, Usage),
           "missing input")
    _check(job == budget.run and job.owner == "04", "scope mismatch")
    _check(all(isinstance(s, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}", s)
               for s in (job.run_id, job.provider, job.purpose, job.gpu)), "bad identity")
    _check(isinstance(job.digest, str) and re.fullmatch("[0-9a-f]{64}", job.digest),
           "bad digest")
    _check(type(job.devices) is int and job.devices == 1, "one GPU only")
    _check(usage.stopped is False and usage.revoked is False, "stop or revocation")
    _check(_valid(now, budget.start, budget.expires, budget.max_hours, budget.max_usd,
                  usage.observed, usage.hours, usage.spent, usage.remaining,
                  usage.peak_vram_fraction, usage.scratch_gib, usage.disk_gib,
                  job.estimate_hours, job.estimate_usd), "invalid meter")
    _check(budget.start <= now < budget.expires and 0 <= now - usage.observed <= 60,
           "stale meter or invalid window")
    _check(job.estimate_hours > 0 and usage.hours < budget.max_hours and usage.remaining > 0,
           "no time")
    _check(usage.spent < budget.max_usd or usage.spent == budget.max_usd == 0, "cost cap")
    _check(usage.peak_vram_fraction <= .90 and usage.disk_gib > 0
           and usage.scratch_gib * 1.2 <= usage.disk_gib, "insufficient reserve")
    if opening:
        _check(usage.hours < .8 * budget.max_hours
               and (not budget.max_usd or usage.spent < .8 * budget.max_usd),
               "reforecast required")
        available = min(usage.remaining, budget.max_hours - usage.hours,
                        (budget.expires - now) / 3600)
        _check(job.estimate_hours <= available and
               job.estimate_usd + usage.spent <= budget.max_usd, "forecast over cap")


class Simulation:
    """One synthetic lease per root. A stale lock requires explicit reconciliation."""

    def __init__(self, root: Path):
        self.path = root / "mock-lease.json"
        _check(root.is_dir() and not any(getattr(x.lstat(), "st_file_attributes", 0) & 1024
                                        or x.is_symlink() for x in (root, *root.parents)),
               "unsafe simulation directory")

    @contextmanager
    def _writer(self):
        lock = self.path.with_suffix(".guard")
        try:
            handle = lock.open("xb")
        except FileExistsError as exc:
            raise Denied("busy or interrupted") from exc
        try:
            with handle:
                yield
        finally:
            lock.unlink()

    @staticmethod
    def _save(path, obj, *, update=False):
        tmp = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
        with tmp.open("xb") as out:
            out.write((json.dumps(obj, sort_keys=True, allow_nan=False) + "\n").encode())
            out.flush()
            os.fsync(out.fileno())
        if update:
            os.replace(tmp, path)
        else:
            os.link(tmp, path)
            tmp.unlink()

    def inspect(self):
        _check(not self.path.is_symlink(), "link")
        try:
            result = json.loads(self.path.read_bytes())
            _check(result["simulation"] is True and result["token"], "bad lease")
            _check(Run(**result["run"]) == Run(**result["budget"]["run"]), "binding")
            return result
        except FileNotFoundError:
            return None
        except (ValueError, KeyError, TypeError) as exc:
            raise Denied("corrupt lease") from exc

    def _owned(self, token):
        lease = self.inspect()
        _check(lease is not None and token == lease["token"], "unknown lease")
        return lease

    def _receipt(self, run_id):
        return self.path.parent / f"closed-{run_id}.json"

    def acquire(self, job, budget, usage, now):
        admit(job, budget, usage, now)
        with self._writer():
            _check(self.inspect() is None and not self._receipt(job.run_id).exists(),
                   "unreleased lease or reused run ID")
            token = uuid.uuid4().hex
            self._save(self.path, dict(simulation=True, run=asdict(job), budget=asdict(budget),
                                       token=token, heartbeat=now, pid=os.getpid(),
                                       last=asdict(usage), halted=False))
            return token

    def heartbeat(self, token, usage, now):
        with self._writer():
            state = self._owned(token)
            _check(state["halted"] is False and not self._receipt(state["run"]["run_id"]).exists(), "halted")
            run = Run(**state["run"])
            grant = Budget(**{**state["budget"], "run": run})
            try:
                admit(run, grant, usage, now, opening=False)
                _check(state["heartbeat"] <= now <= state["heartbeat"] + 60, "missed heartbeat")
                _check(all(getattr(usage, x) >= state["last"][x]
                           for x in ("observed", "hours", "spent")), "meter rollback")
            except Denied:
                self._save(self.path, {**state, "halted": True}, update=True)
                raise
            self._save(self.path, {**state, "last": asdict(usage), "heartbeat": now}, update=True)

    def release(self, token, *, worker_stopped, volumes_checked, billing_checked):
        with self._writer():
            state = self._owned(token)
            _check(all(x is True for x in (worker_stopped, volumes_checked, billing_checked)),
                   "provider reconciliation incomplete")
            receipt = self._receipt(state["run"]["run_id"])
            final = dict(simulation=True, run=state["run"], last=state["last"],
                         worker_stopped=True, volumes_checked=True, billing_checked=True)
            if receipt.exists():
                # A crash may have persisted the final bytes without unlinking the lease.
                expected = (json.dumps(final, sort_keys=True, allow_nan=False) + "\n").encode()
                _check(not receipt.is_symlink() and receipt.read_bytes() == expected, "receipt mismatch")
            else:
                self._save(receipt, final)
            self.path.unlink()
            return receipt

"""Streaming FSM to separate <think>...</think> reasoning from visible answer deltas."""

from __future__ import annotations

from typing import List, Literal, Tuple

StreamChannel = Literal["think", "answer"]

_OPEN_TAGS = ("<think>", "<{think>", "{think>")
_CLOSE_TAGS = ("</think>", "</{think>", "{/think>")
_ALL_TAGS = _OPEN_TAGS + _CLOSE_TAGS


def _find_earliest_tag(text: str, tags: Tuple[str, ...]) -> Tuple[int, str]:
    best_idx = -1
    best_tag = ""
    low = text.lower()
    for tag in tags:
        idx = low.find(tag)
        if idx != -1 and (best_idx == -1 or idx < best_idx):
            best_idx = idx
            best_tag = tag
    return best_idx, best_tag


def _longest_tag_prefix_suffix(text: str, tags: Tuple[str, ...]) -> int:
    """Return length of trailing suffix of `text` that could be a partial prefix of any tag."""
    low = text.lower()
    max_len = min(len(low), max(len(t) for t in tags) - 1)
    for k in range(max_len, 0, -1):
        suffix = low[-k:]
        if any(t.startswith(suffix) for t in tags):
            return k
    return 0


class ThinkStreamFSM:
    """Real-time finite state machine separating `<think>...</think>` blocks from answers."""

    def __init__(self) -> None:
        self._in_think = False
        self._buffer = ""

    @property
    def in_think(self) -> bool:
        return self._in_think

    def feed(self, chunk: str) -> List[Tuple[StreamChannel, str]]:
        if not chunk:
            return []
        self._buffer += chunk
        emissions: List[Tuple[StreamChannel, str]] = []

        while self._buffer:
            tags = _CLOSE_TAGS if self._in_think else _ALL_TAGS
            idx, matched = _find_earliest_tag(self._buffer, tags)
            if idx != -1:
                if idx > 0:
                    channel: StreamChannel = "think" if self._in_think else "answer"
                    emissions.append((channel, self._buffer[:idx]))
                self._buffer = self._buffer[idx + len(matched) :]
                if self._in_think or matched in _OPEN_TAGS:
                    self._in_think = not self._in_think
                # Stray closing tag while in_think=False is stripped silently
                continue

            hold_len = _longest_tag_prefix_suffix(self._buffer, tags)
            emit_len = len(self._buffer) - hold_len
            if emit_len > 0:
                channel = "think" if self._in_think else "answer"
                emissions.append((channel, self._buffer[:emit_len]))
                self._buffer = self._buffer[emit_len:]
            break

        return emissions

    def flush(self) -> List[Tuple[StreamChannel, str]]:
        if not self._buffer:
            return []
        channel: StreamChannel = "think" if self._in_think else "answer"
        rem = self._buffer
        self._buffer = ""
        return [(channel, rem)]

"""Local browser tests only. Never persist model inputs, answers or session IDs."""

import json
import math
import re
import unicodedata

MODEL = {
    "llm": "Mô hình soạn lời giải",
    "llm_repaired": "Mô hình soạn và hiệu chỉnh lời giải",
}
RULES = {"symbolic", "evidence_rule"}
REASONS = {"unavailable", "timeout", "rejected", "empty", "incomplete"}
ATTRIBUTION = (
    "answer_source",
    "model_attempted",
    "model_fallback",
    "model_fallback_reason",
)

# readChat only publishes after [DONE]. Independently require the complete SSE
# body below. Record both DOM milestones in each tab, before polling from Python.
WATCH = """
() => {
  const known = new Set(document.querySelectorAll('.turn'));
  const state = window.answerWatch = {};
  let scheduled = false;
  const watch = new MutationObserver(() => {
    if (state.start == null || scheduled) return;
    const turn = [...document.querySelectorAll('.turn')].find(t => !known.has(t));
    const prose = turn?.querySelector('.answer-body .legal');
    if (!prose?.innerText?.trim() || !prose.getClientRects().length) return;
    state.visible ??= performance.now() - state.start;
    const ready = () => prose.isConnected && prose.getClientRects().length &&
      !turn.querySelector('.waiting, [data-document-pending]');
    if (!ready()) return;
    scheduled = true;
    requestAnimationFrame(() => {
      scheduled = false;
      if (!ready() || !prose.innerText.trim()) return;
      state.complete = performance.now() - state.start;
      watch.disconnect();
    });
  });
  watch.observe(document.body, {childList:true,subtree:true,characterData:true,attributes:true});
  document.querySelector('.send').addEventListener('click', () => {
    state.start = performance.now();
    state.epoch = performance.timeOrigin + state.start;
  }, {once:true, capture:true});
}
"""


def worker_origin(simulated=None):
    # A caller-provided generator, even with simulated=False, is not proof of
    # a GPU run. Only the separate operator's receipts can establish that.
    return "simulated" if simulated is True else "unverified"


def provenance(meta):
    final = meta.get("final_provenance")
    assert (
        isinstance(final, dict)
        and isinstance(final.get("session_id"), str)
        and final["session_id"].strip()
    )
    for key in ATTRIBUTION:
        assert key in meta and key in final, key
        assert type(meta[key]) is type(final[key]) and meta[key] == final[key], key
    user, assistant = final.get("user_turn_id"), final.get("assistant_turn_id")
    assert type(user) is int and type(assistant) is int and 0 < user < assistant
    assert type(meta.get("turn_id")) is int and meta["turn_id"] == assistant
    return final


def classify(meta, calls):
    """Identify the Portal's final source independently of worker identity."""
    provenance(meta)
    source, reason = meta["answer_source"], meta["model_fallback_reason"]
    assert type(calls) is int and calls >= 0
    assert meta["model_attempted"] is (calls > 0), "Inconsistent request count"
    if meta["model_fallback"] is True:
        assert calls and source in RULES and reason in REASONS
        assert meta.get("outcome") in {"answer", "fallback"}
        return "fallback"
    assert meta["model_fallback"] is False and reason is None
    if source == "evidence_only" and meta.get("outcome") in {"answer", "fallback"}:
        return "evidence_only"
    if meta.get("outcome") != "answer":
        return "unanswered"
    if not calls:
        assert source not in MODEL and meta.get("raw_llm_used") is False
        return "rule" if source in RULES else "unanswered"
    assert source in MODEL and meta.get("raw_llm_used") is True
    assert meta.get("finish_reason") == "stop"
    assert source != "llm_repaired" or calls >= 2
    return "model"


def parse_stream(payload):
    """Check the pinned Portal's atomic framing, independent of the UI parser."""
    payload = payload.replace("\r\n", "\n")
    assert payload.endswith("\n\n"), "Incomplete event"
    events = []
    done = False
    for block in payload.split("\n\n"):
        lines = [
            line for line in block.split("\n") if line and not line.startswith(":")
        ]
        if not lines:
            continue
        assert not done and all(line.startswith("data:") for line in lines)
        data = "\n".join(line[5:].lstrip() for line in lines)
        if data.strip() == "[DONE]":
            done = True
            continue
        try:
            event = json.loads(data)
        except ValueError:
            raise AssertionError("Invalid SSE data") from None
        assert isinstance(event, dict) and event.get("type") in {
            "provenance",
            "symbolic_anchor",
            "error",
            "answer",
            "telemetry",
        }
        events.append(event)
    kinds = [e["type"] for e in events]
    assert done and kinds[-2:] == ["answer", "telemetry"]
    assert (
        kinds.count("answer")
        == kinds.count("telemetry")
        == kinds.count("provenance")
        == 1
    )
    answer, meta = events[-2].get("content"), events[-1].get("data")
    assert isinstance(answer, str) and isinstance(meta, dict)
    assert "\ufffd" not in answer
    if meta.get("outcome") in {"answer", "fallback"}:
        assert answer.strip() and "error" not in kinds
    initial = next(e["data"] for e in events if e["type"] == "provenance")
    assert initial.get("session_id") == provenance(meta)["session_id"]
    return answer, meta


def check_saved(history, answer, meta):
    """Runners submit one question per fresh conversation."""
    final = provenance(meta)
    assert history.get("session_id") == final["session_id"]
    assert history.get("last_turn_id") == meta["turn_id"]
    assert history.get("id") == final["user_turn_id"]
    turns = history.get("turns")
    assert isinstance(turns, list) and len(turns) == 1
    turn = turns[0]
    assert turn.get("state") == "complete"
    assert turn.get("user_turn_id") == final["user_turn_id"]
    assert turn.get("answer") == answer, "Stored text differs from SSE"
    restored = turn["telemetry"]
    assert provenance(restored) == final, "Stored provenance differs from SSE"
    assert restored == meta, "Stored telemetry differs from SSE"


def timing(kind, watch):
    first, complete = watch.get("visible"), watch.get("complete")
    solved = kind in {"model", "fallback", "rule"}
    if solved or first is not None or complete is not None:
        assert first is not None and complete is not None
        assert 0 <= first <= complete and math.isfinite(complete)
    return {
        "visible_ms": first,
        "complete_ms": complete,
        "first_30s": solved and first <= 30000,
        "complete_90s": solved and complete <= 90000,
    }


def check_text(markdown, rendered):
    """Compare the ordered letters and digits of the runner's GFM examples.

    Exclude inserted reference labels, link destinations and Markdown list
    numbering. Exact unmodified text is checked separately via check_saved.
    """

    def words(s):
        return "".join(c for c in unicodedata.normalize("NFC", s) if c.isalnum())

    text = re.sub(r"\[([^\]\n]*)\]\([^)]+\)", r"\1", markdown)
    text = re.sub(r"(?m)^[ \t]*\d+[.)][ \t]+", "", text)
    visible = re.sub(r"⁽[^⁾]*⁾", "", rendered)
    assert "\ufffd" not in rendered and words(visible)
    assert words(text) == words(visible), "Rendered text differs from the answer"


def read_display(page, answer):
    page.wait_for_function(
        "Number.isFinite(window.answerWatch?.complete)", timeout=15000
    )
    body = page.locator(".answer-body .legal")
    assert body.count() == 1 and body.is_visible()
    assert not page.locator(".waiting, [data-document-pending]").count()
    rendered = body.inner_text()
    assert "\ufffd" not in rendered and not body.locator(".katex-error").count()
    # innerText can contain both the accessible MathML and the visual
    # formula. Compare each formula once, with its original TeX annotation.
    comparable = body.evaluate("""el => {
      if (!el.querySelector('.katex')) return el.innerText;
      const copy = el.cloneNode(true);
      for (const formula of copy.querySelectorAll('.katex')) {
        const source = formula.querySelector('annotation[encoding="application/x-tex"]');
        if (!source?.textContent) throw new Error('Missing math annotation');
        formula.replaceWith(source.textContent);
      }
      return copy.textContent;
    }""")
    check_text(answer, comparable)
    return rendered, page.evaluate("window.answerWatch")

"""One replay claim and one visible turn per submitted exam, with bounded child calls."""
from __future__ import annotations

import asyncio
from datetime import date
import re
import sqlite3
import time

from VietLawAssist_Cloud_V2.rag.effective_text import UnclearEventDate

from .exam_estate import solve_estate_exam
from .estate_exam_writer import write_estate
from .exam_verified import specialized_answers, verified_section
from .v3_chat import ChatTrace, legal_freshness


def _part_row(part, status, source, source_ids=(), day=None):
    return {
        "label": part.label, "start": part.start, "end": part.end, "mode": part.mode,
        "status": status, "source": source, "source_ids": list(dict.fromkeys(source_ids)),
        "depends_on": list(part.depends_on), "requires_results": list(part.requires_results), "as_of": day,
    }


def _numbered_answers(parts, text):
    # All headings in this branch come from the validated solver, never the model.
    for part in parts:
        text = re.sub(rf"(?im)^### {re.escape(part.key)}\)\s*([^\n]*)",
                      lambda m: f"## {part.label}\n\n**{m[1]}**", text, count=1)
    return text


async def _paired(app, req, trace, result, hit):
    parts = trace.exam.parts
    def clarify(message):
        return message, [_part_row(p, "clarification", "clarification") for p in parts], {"statutory_hits": []}, []

    if result["status"] == "clarify":
        return clarify(result["answer"])
    try:
        day = app.state.unified_rag.resolve_as_of(req.query, req.as_of)
    except UnclearEventDate as exc:
        return clarify(str(exc))
    response = await write_estate(req.query, result, app=app, as_of=day, trace=trace)
    start = date.fromisoformat(response["as_of"])
    hits = [{**hit(doc, i, start), "as_of": response["as_of"]} for i, doc in enumerate(response["docs"], 1)]
    ids = [item["doc_id"] for item in hits]
    by_scenario = {s["label"]: {ref.replace(":", "_D") for ref in s["required_sources"]}
                   for s in result["numeric"]["scenarios"]}
    scenario_ids = set().union(*by_scenario.values())
    rows = [_part_row(p, response["status"], response["source"],
                      [doc for doc in ids if doc in by_scenario.get(p.key, scenario_ids)],
                      response["as_of"]) for p in parts]
    meta = dict(statutory_hits=hits, warnings=response["warnings"], missing_citations=response["missing_ids"],
                as_of=response["as_of"], as_of_until=response["as_of_until"])
    if response["status"] == "answer":
        common_ids = {ref.replace(":", "_D") for ref in result["preamble_sources"]}
        meta["preamble_sources"] = {
            "source_ids": [key for key in ids if key in common_ids],
            "as_of": response["as_of"], "as_of_until": response["as_of_until"],
        }
        for row in rows:
            row["verified_parts"] = {"source_ids": row["source_ids"], "symbolic_calculation": "complete"}
        meta.update(numeric=result["numeric"], facts=result["facts"])
    trace.coverage.update(available=len(ids), required=len(result["required_sources"]),
                          packed=len(ids) if response["attempted"] else 0)
    stat = {k: response.get(k) for k in ("prompt_tokens", "completion_tokens", "evidence_tokens", "draft_source",
                                        "model_contribution", "usage_receipts")}
    stat.update(model_attempted=response["attempted"], model_eligible=response["status"] == "answer",
                repaired=response["repaired"], model_fallback=response["fallback"], model_authored=False)
    return _numbered_answers(parts, response["answer"]), rows, meta, [stat]


async def _separate(app, req, request, trace, run, hit):
    rows, stats, sections = [], [], {}
    meta = {"statutory_hits": [], "textbook_hits": [], "warnings": [], "missing_citations": []}
    hits, done = set(), set()
    trace.advance("solver")
    prepared = await asyncio.to_thread(specialized_answers, trace.exam, app.state.unified_rag.legal)
    trace.advance(None)
    for part in trace.exam.parts:
        remaining = trace.deadline - time.perf_counter()
        if part.label not in prepared and (not set(part.requires_results).issubset(done) or remaining <= 0):
            sections[part.label] = ("Chưa đủ kết quả từ các ý trước để kết luận." if remaining > 0 else
                                    "Đã hết thời gian xử lý. Hãy gửi riêng ý này cùng dữ kiện liên quan.")
            rows.append(_part_row(part, "partial", "incomplete"))
            continue
        child = ChatTrace(trace.request_id, remaining)
        child.queue, child.part_label, child.deadline = trace.queue, part.label, trace.deadline
        child.started = trace.started
        child.advance("interpretation")
        prompt = part.prompt
        if part.requires_results and part.label not in prepared:
            prior = "\n".join(f"{name}. {sections[name]}" for name in part.requires_results)
            prompt = f"{part.context}\n\nKết quả đã đối chiếu của các ý liên quan:\n{prior}\n\n{part.question}"
        child_req = req.model_copy(update={"query": prompt, "archetype_mode": part.mode,
                                           "messages": [], "inheritance_case_action": "new"})
        try:
            if part.label in prepared:
                result = prepared[part.label]
                answer, source, day, evidence, extra, metric = await verified_section(
                    app, part, result, child, hit,
                )
                for item in evidence:
                    pair = item["doc_id"], item["as_of"]
                    if pair not in hits:
                        hits.add(pair)
                        meta["statutory_hits"].append({**item, "rank": len(meta["statutory_hits"]) + 1})
                rows.append({**_part_row(part, result["status"], source, result["source_ids"], day), **extra})
                if result["status"] == "answer":
                    done.add(part.label)
                sections[part.label] = answer
                stats.append(metric)
                continue
            async with asyncio.timeout(max(0, trace.deadline - time.perf_counter())):
                reply, error = await run(child_req, None, request, child, exam_part=part)
        except (OSError, sqlite3.OperationalError):
            sections[part.label] = "Chưa xử lý được ý này. Hãy gửi lại cùng dữ kiện liên quan."
            rows.append(_part_row(part, "error", "unavailable"))
            stats.append({"label": part.label, "model_attempted": any(
                key in child.durations or child.stage == key for key in ("generation", "repair")),
                "model_eligible": None, "model_authored": False, "model_fallback": False,
                "repaired": False, "fallback_reason": "part_interrupted"})
            continue
        finally:
            child.advance(None)
            for stage, elapsed in child.durations.items():
                trace.durations[stage] += elapsed
        stat, prov = reply["telemetry"], reply["provenance"]
        day = prov.get("as_of")
        source = prov["answer_source"]
        outcome = stat["outcome"]
        if error:
            outcome = "error"
        elif source in ("clarification", "missing_context"):
            outcome = "clarification"
        elif source in ("scope_abstain", "retrieval_abstain", "evidence_only") or prov.get("study_scope") == "off_topic":
            outcome = "abstain"
        if outcome not in {"answer", "clarification", "abstain", "error"}:
            outcome = "partial"
        if outcome == "answer":
            done.add(part.label)
        sections[part.label] = reply["answer"]
        source_ids = []
        for key in ("statutory_hits", "textbook_hits"):
            for item in prov.get(key, []):
                ident = item["doc_id"]
                source_ids.append(ident)
                dated = day if key == "statutory_hits" else None
                if (ident, dated) in hits:
                    continue
                hits.add((ident, dated))
                meta[key].append({**item, "rank": len(meta[key]) + 1, **({"as_of": dated} if dated else {})})
        meta["warnings"].extend(f"{part.label} · {warning}" for warning in prov.get("warnings", ()))
        meta["missing_citations"].extend(prov.get("missing_citations", ()))
        row = _part_row(part, outcome, source, source_ids, day)
        if prov.get("evidence_basis"):
            row["basis"] = prov["evidence_basis"]
            row["requested_as_of"] = prov["requested_as_of"]
        if outcome == "answer":
            row["verified_parts"] = prov.get("verified_parts", {})
        rows.append(row)
        stats.append({"label": part.label, **{k: stat.get(k) for k in (
            "model_attempted", "model_eligible", "model_authored", "model_fallback", "model_contribution", "repaired",
            "completion_tokens", "prompt_tokens", "usage_receipts", "fallback_reason",
            "evidence_coverage", "stage_timings_ms")}})
    return "\n\n".join(f"## {label}\n\n{answer}" for label, answer in sections.items()), rows, meta, stats


async def answer_exam(app, req, request, trace, run, hit):
    state = app.state
    session, exam = req.session_id, trace.exam
    trace.interpretation = exam.as_dict()
    mode = trace.interpretation["mode"]
    user_id = state.session_store.append_turn(session, "user", req.query, mode=mode)
    paired = None
    if mode == "CIVIL_INHERIT":
        trace.advance("solver")
        paired = await asyncio.to_thread(solve_estate_exam, req.query)
    if paired:
        answer, rows, meta, stats = await _paired(app, req, trace, paired, hit)
    else:
        answer, rows, meta, stats = await _separate(app, req, request, trace, run, hit)

    if "verified_parts" not in meta:
        verified = [row.get("verified_parts", {}) for row in rows]
        meta["verified_parts"] = {
            key: sorted({identifier for item in [*verified, meta.get("preamble_sources", {})]
                         for identifier in item.get(key, [])})
            for key in ("source_ids", "textbook_ids")
        }
        # A mixed exam cannot be marked as a fully verified numerical solution.
        meta["verified_parts"]["symbolic_calculation"] = (
            "complete" if all(item.get("symbolic_calculation") == "complete" for item in verified) else "none"
        )
    trace.advance("saving")
    complete = all(row["status"] == "answer" for row in rows)
    sources = {row["source"] for row in rows}
    source = next(iter(sources)) if len(sources) == 1 else "mixed"
    attempted = any(bool(stat["model_attempted"]) for stat in stats)
    used_fallback = any(bool(stat["model_fallback"]) for stat in stats)
    common = trace.metadata(state.settings, attempted=attempted,
                            repaired=any(stat["repaired"] for stat in stats),
                            fallback="part_fallback" if used_fallback else None,
                            eligible=any(stat["model_eligible"] for stat in stats), source=source)
    common.update(model_fallback=used_fallback, answer_source=source, mode=mode,
                  model_authored=complete and bool(stats) and all(stat.get("model_authored") for stat in stats))
    outline = {"version": 1, "complete": complete, "parts": rows,
               "model_authored_labels": [r["label"] for r in rows if r["source"] in ("llm", "llm_repaired")]}
    for key in ("facts", "numeric", "preamble_sources"):
        if key in meta:
            outline[key] = meta.pop(key)
    provenance = {**meta, **common, "session_id": session, "user_turn_id": user_id, "exam": outline,
                  "corpus_sha256": state.corpus_store.corpus_sha256, "abstain": {"should_abstain": not complete}}
    # A compound exam can use several dates. Keep them on their own hits.
    days = [date.fromisoformat(item["as_of"]) for item in meta["statutory_hits"] if item.get("as_of")]
    if days:
        if meta.get("as_of_until"):
            days.append(date.fromisoformat(meta["as_of_until"]))
        provenance.update(legal_freshness(state.unified_rag.legal, max(days)))
    telemetry = {**common, "exam_components": stats, "raw_llm_used": attempted,
                 "total_ms": round((time.perf_counter() - trace.started) * 1000, 2),
                 "outcome": "answer" if complete else "partial",
                 **{k: sum((stat.get(k) or 0) for stat in stats)
                    for k in ("prompt_tokens", "completion_tokens", "usage_receipts")}}
    turn = state.session_store.append_turn(session, "assistant", answer, mode=mode, provenance=provenance,
                                           telemetry=telemetry, expected_tail_id=user_id)
    provenance["assistant_turn_id"] = turn
    telemetry.update(turn_id=turn, final_provenance=provenance)
    state.metrics.record_chat(raw_llm_used=attempted, ttft_ms=0.0, abstained=not complete)
    return {"session_id": session, "turn_id": turn, "mode": mode, "provenance": provenance,
            "symbolic_anchor": None, "think": "", "answer": answer, "telemetry": telemetry}, None

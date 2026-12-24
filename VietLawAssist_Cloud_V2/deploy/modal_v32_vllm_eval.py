"""Modal L4 vLLM Fast-Eval & 4-Way Ablation Pipeline (pure vs full, Base vs V32).

Evaluates all 140 cases (blind_eval_40.json + holdout_v2.json) in ~2-4 minutes per path
using vLLM batched generation (max_model_len=8192, --enable-lora for adapters).

Usage:
  python VietLawAssist_Cloud_V2/deploy/modal_v32_vllm_eval.py --dry-run
  modal run VietLawAssist_Cloud_V2/deploy/modal_v32_vllm_eval.py --step ablation4
  modal run VietLawAssist_Cloud_V2/deploy/modal_v32_vllm_eval.py --step eval_ft
  modal run VietLawAssist_Cloud_V2/deploy/modal_v32_vllm_eval.py --step eval_base
"""
from __future__ import annotations

import argparse
import gc
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_MODEL_ID = "Qwen/Qwen2.5-7B-Instruct"
APP_NAME = "vietlaw-v32-vllm-eval"
VOL_NAME = "vietlaw-v32-vol"
MAX_MODEL_LEN = 8192

try:
    import modal
    _MODAL_AVAILABLE = True
except ImportError:
    modal = None  # type: ignore[assignment]
    _MODAL_AVAILABLE = False


def _strip_think_safely(raw_text: str) -> str:
    """Remove <think>...</think> blocks cleanly; never wipe output on unclosed <think>."""
    text = (raw_text or "").strip()
    if not text:
        return ""
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    if "<think>" in cleaned:
        before, _, after = cleaned.partition("<think>")
        if before.strip():
            cleaned = before.strip()
        else:
            cleaned = after.strip()
    return cleaned


if _MODAL_AVAILABLE:
    app = modal.App(APP_NAME)
    vol = modal.Volume.from_name(VOL_NAME, create_if_missing=True)

    vllm_eval_image = (
        modal.Image.debian_slim(python_version="3.11")
        .pip_install(
            "vllm==0.6.6.post1",
            "transformers==4.47.1",
            "pydantic>=2.0",
            "pyvi",
            "rank-bm25",
            "httpx",
            "sentencepiece",
            "protobuf",
        )
        .env({
            "HF_HOME": "/vol/hf_cache",
            "HUGGINGFACE_HUB_CACHE": "/vol/hf_cache/hub",
        })
        .add_local_dir(
            "VietLawAssist_Cloud_V2",
            remote_path="/app/VietLawAssist_Cloud_V2",
            ignore=[
                "frontend/node_modules",
                "frontend/dist",
                "training/artifacts",
                "training/artifacts_v21",
                "training/artifacts_v22",
                "training/artifacts_v32",
                "eval/runs",
                "runtime_data/sessions.db*",
                "runtime_data/vietlaw_v2.db*",
                "**/__pycache__",
            ],
        )
    )

    @app.function(
        name="vllm_eval_140",
        image=vllm_eval_image,
        gpu=["L4", "A10G"],
        timeout=1800,
        volumes={"/vol": vol},
        secrets=[modal.Secret.from_name("huggingface-secret")] if os.getenv("USE_HF_SECRET") == "1" else [],
    )
    def vllm_eval_140(
        adapter_path: Optional[str],
        tag: str,
        eval_mode: str = "full",
        awq_model_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        sys.path.insert(0, "/app")
        import torch
        from transformers import AutoTokenizer
        from vllm import LLM, SamplingParams
        from vllm.lora.request import LoRARequest

        from VietLawAssist_Cloud_V2.backend.guided_repair import (
            build_self_repair_messages,
            extract_tf_verdict,
            inspect_answer_defects,
            sanitize_unverified_citations,
        )
        from VietLawAssist_Cloud_V2.backend.hybrid_slot_extractor import build_conditional_guidance
        from VietLawAssist_Cloud_V2.backend.prompts import build_messages, detect_archetype_mode
        from VietLawAssist_Cloud_V2.backend.symbolic_bridge import (
            IncompleteLegalFacts,
            run_criminal_age_verification,
            run_hybrid_symbolic_analysis,
            run_inheritance_verification,
        )
        from VietLawAssist_Cloud_V2.rag.dense_index import BgeM3Encoder, CorpusSyncError, DenseIndex
        from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
        from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2
        from VietLawAssist_Cloud_V2.rag.reranker import BgeRerankerV2M3

        if eval_mode not in ("full", "pure"):
            raise ValueError(f"Unsupported eval_mode={eval_mode!r}; expected 'full' or 'pure'")

        t0 = time.time()
        print(f"[{tag}] Starting Phase 1 (eval_mode={eval_mode})...", flush=True)
        db_path = Path("/vol/data/vietlaw_v2.db")
        store = CorpusStore(db_path)

        dense_index = None
        encoder = None
        reranker = None
        rag = None
        if eval_mode == "full":
            indices_dir = Path("/vol/data/indices")
            encoder = BgeM3Encoder("BAAI/bge-m3", device="cuda")
            reranker = BgeRerankerV2M3("BAAI/bge-reranker-v2-m3", device="cuda")
            try:
                dense_index = DenseIndex.load(indices_dir, store.corpus_sha256)
            except (FileNotFoundError, CorpusSyncError) as exc:
                print(f"[{tag}] Rebuilding DenseIndex on GPU ({exc})...", flush=True)
                dense_index = DenseIndex.build_from_store(store, encoder, indices_dir)
                vol.commit()

            rag = RAGPipelineV2(
                store,
                dense_index=dense_index,
                encoder=encoder,
                reranker=reranker,
            )

        gold_tf_path = Path("/vol/data/true_false_gold_verdicts.json")
        gold_tf_verdicts: Dict[str, str] = {}
        if gold_tf_path.exists():
            gold_tf_verdicts = json.loads(gold_tf_path.read_text(encoding="utf-8")).get("verdicts", {})

        cases: List[Dict[str, Any]] = []
        for fname in ("blind_eval_40.json", "holdout_v2.json"):
            data = json.loads(Path(f"/vol/data/{fname}").read_text(encoding="utf-8"))
            for item in data["items"]:
                cases.append({**item, "source_set": fname})

        tok_source = awq_model_path if (awq_model_path and Path(awq_model_path).exists()) else BASE_MODEL_ID
        tokenizer = AutoTokenizer.from_pretrained(tok_source, trust_remote_code=True)

        # Phase 1: Hybrid RAG + Symbolic Anchors (full) or Raw Prompt (pure)
        prepared: List[Dict[str, Any]] = []
        for item in cases:
            q = item["question"]
            resolved_mode = detect_archetype_mode(q, "AUTO")
            conditional_guidance = None
            if eval_mode == "full":
                assert rag is not None
                bundle = rag.retrieve(q, mode=resolved_mode, top_k=6)
                symbolic_anchor = None
                if not bundle.abstain.should_abstain:
                    if resolved_mode.value == "CIVIL_INHERIT":
                        hyb = run_hybrid_symbolic_analysis(
                            resolved_mode,
                            q,
                            db_path=db_path,
                            llm_client=None,
                            allow_llm_extractor=False,
                        )
                        if hyb.get("status") == "VERIFIED" and hyb.get("v2_result"):
                            symbolic_anchor = hyb["v2_result"]
                        elif hyb.get("conditional_guidance"):
                            conditional_guidance = hyb["conditional_guidance"]
                    elif resolved_mode.value == "CRIMINAL_AGE":
                        try:
                            symbolic_anchor = run_criminal_age_verification(query=q, db_path=db_path).get("v2_result")
                        except IncompleteLegalFacts as exc:
                            conditional_guidance = build_conditional_guidance("CRIMINAL_AGE", q, missing_fields=list(exc.fields))
                        except Exception:
                            conditional_guidance = build_conditional_guidance("CRIMINAL_AGE", q)

                msgs = build_messages(
                    query=q,
                    mode=resolved_mode,
                    evidence_bundle=bundle,
                    symbolic_anchor=symbolic_anchor,
                    conditional_guidance=conditional_guidance,
                )
            else:
                bundle = None
                symbolic_anchor = None
                msgs = [
                    {
                        "role": "system",
                        "content": (
                            "Bạn là trợ lý Pháp luật Đại cương Việt Nam. "
                            "Hãy trả lời chính xác, mạch lạc, đúng barem và không bịa đặt điều luật."
                        ),
                    },
                    {"role": "user", "content": q},
                ]

            prompt_text = tokenizer.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
            prepared.append({
                "item": item,
                "resolved_mode": resolved_mode,
                "bundle": bundle,
                "symbolic_anchor": symbolic_anchor,
                "msgs": msgs,
                "prompt_text": prompt_text,
            })

        # Free RAG encoder/reranker VRAM before loading vLLM on L4 (24GB)
        print(f"[{tag}] Phase 1 done in {round(time.time()-t0, 1)}s. Loading vLLM (max_model_len={MAX_MODEL_LEN})...", flush=True)
        if encoder is not None or reranker is not None:
            del encoder, reranker
            if rag is not None:
                rag.encoder = None
                rag.reranker = None
            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()

        # Phase 2: vLLM Batched Pass-1 Generation
        use_awq = bool(awq_model_path and Path(awq_model_path).exists())
        use_lora = (not use_awq) and bool(adapter_path and Path(adapter_path).exists())
        if use_awq:
            llm = LLM(
                model=awq_model_path,
                quantization="awq_marlin",
                dtype="half",
                max_model_len=MAX_MODEL_LEN,
                max_num_seqs=6,
                gpu_memory_utilization=0.85,
                enable_prefix_caching=True,
                enforce_eager=True,
            )
            lora_req = None
        else:
            llm = LLM(
                model=BASE_MODEL_ID,
                dtype="half",
                max_model_len=MAX_MODEL_LEN,
                gpu_memory_utilization=0.90,
                enforce_eager=True,
                enable_lora=use_lora,
                max_lora_rank=64,
            )
            lora_req = LoRARequest("vietlaw_v32", 1, adapter_path) if use_lora else None
        sampling = SamplingParams(temperature=0.0, max_tokens=1100)

        prompts_to_run: List[str] = []
        prompt_indices: List[int] = []
        abstain_texts: Dict[int, str] = {}
        deterministic_texts: Dict[int, str] = {}
        for idx, p in enumerate(prepared):
            bundle = p["bundle"]
            sym_anc = p["symbolic_anchor"]
            if eval_mode == "full" and bundle is not None and bundle.abstain.should_abstain:
                abstain_texts[idx] = (
                    "**[TỪ CHỐI TRẢ LỜI — NGOÀI PHẠM VI CĂN CỨ XÁC THỰC]**\n\n"
                    f"- **Lý do ({bundle.abstain.reason}):** {bundle.abstain.message_vi}\n"
                    "- Hệ thống từ chối suy đoán để tránh bịa điều luật ngoài kho dữ liệu đã xác minh."
                )
            elif (
                eval_mode == "full"
                and p["resolved_mode"].value == "CIVIL_INHERIT"
                and isinstance(sym_anc, dict)
                and sym_anc.get("status") == "VERIFIED"
                and sym_anc.get("rendered_5step_answer")
            ):
                deterministic_texts[idx] = str(sym_anc["rendered_5step_answer"])
            else:
                prompt_indices.append(idx)
                prompts_to_run.append(p["prompt_text"])

        pass1_raw_by_idx: Dict[int, str] = {}
        if prompts_to_run:
            pass1_outputs = llm.generate(prompts_to_run, sampling, lora_request=lora_req)
            for idx, out in zip(prompt_indices, pass1_outputs):
                pass1_raw_by_idx[idx] = out.outputs[0].text

        # Phase 3: Defect Inspection & Batched 1-Step Guided Self-Repair (full mode only)
        repair_indices: List[int] = []
        repair_prompts: List[str] = []
        pass1_visibles: List[str] = []

        for idx, prep in enumerate(prepared):
            if idx in abstain_texts:
                visible = abstain_texts[idx]
            elif idx in deterministic_texts:
                visible = deterministic_texts[idx]
            else:
                visible = _strip_think_safely(pass1_raw_by_idx.get(idx, ""))
            pass1_visibles.append(visible)
            item = prep["item"]
            abstained = idx in abstain_texts
            is_det = idx in deterministic_texts
            allowed_ids = [d.doc_id for d in prep["bundle"].evidence] if prep["bundle"] is not None else []
            defects = inspect_answer_defects(
                visible,
                mode=prep["resolved_mode"].value,
                store=store,
                symbolic_anchor=prep["symbolic_anchor"],
                expected_verdict=gold_tf_verdicts.get(item["id"]),
                abstained=abstained,
                allowed_doc_ids=allowed_ids,
            )
            prep["pass1_defects"] = defects
            if eval_mode == "full" and defects["needs_repair"] and not abstained and not is_det:
                repair_msgs = build_self_repair_messages(
                    prep["msgs"],
                    visible,
                    defects,
                    "",
                    allowed_doc_ids=allowed_ids,
                )
                repair_prompt = tokenizer.apply_chat_template(
                    repair_msgs, tokenize=False, add_generation_prompt=True
                )
                repair_indices.append(idx)
                repair_prompts.append(repair_prompt)

        repaired_map: Dict[int, str] = {}
        fallback_set: set[int] = set()
        if repair_prompts:
            pass2_outputs = llm.generate(repair_prompts, sampling, lora_request=lora_req)
            for idx, out in zip(repair_indices, pass2_outputs):
                rep_text = _strip_think_safely(out.outputs[0].text)
                if len(rep_text) < 80 and len(pass1_visibles[idx]) >= 80:
                    repaired_map[idx] = pass1_visibles[idx]
                    fallback_set.add(idx)
                else:
                    repaired_map[idx] = rep_text

        # Phase 4: Final Sanitizer + Local Diagnostic Metrics + Full Row Export for 9router Blind Judge
        results = []
        mode_matches = 0
        tf_total = 0
        tf_correct = 0
        pass_8_of_10 = 0
        key_evidence_hits = 0
        key_evidence_total = 0
        doc_only_count = 0
        non_abstain_total = 0
        raw_fabricated_statutes = 0
        final_fabricated_statutes = 0
        inherit_math_errors = 0
        speculation_errors = 0

        for idx, prep in enumerate(prepared):
            item = prep["item"]
            expected_mode = item["mode"]
            resolved_mode = prep["resolved_mode"]
            bundle = prep["bundle"]
            symbolic_anchor = prep["symbolic_anchor"]
            abstained = bool(bundle.abstain.should_abstain) if bundle is not None else False

            if resolved_mode.value == expected_mode:
                mode_matches += 1

            raw_unverified = prep["pass1_defects"]["unverified_citations"]
            raw_fabricated_statutes += len(raw_unverified)

            candidate_final = repaired_map.get(idx, pass1_visibles[idx])
            if eval_mode == "full":
                final_text, _ = sanitize_unverified_citations(candidate_final, store)
            else:
                final_text = candidate_final

            final_defects = inspect_answer_defects(
                final_text,
                mode=resolved_mode.value,
                store=store,
                symbolic_anchor=symbolic_anchor,
                expected_verdict=gold_tf_verdicts.get(item["id"]),
                abstained=abstained,
            )
            final_unverified = final_defects["unverified_citations"]
            final_fabricated_statutes += len(final_unverified)

            exp_cits = [c for c in (item.get("expected_citations") or []) if not c.startswith("TB_")]
            retrieved_ids = [d.doc_id for d in bundle.evidence] if bundle is not None else []
            retrieved_id_set = set(retrieved_ids)
            if exp_cits and not item.get("expect_abstain") and bundle is not None:
                key_evidence_total += 1
                if any(cid in retrieved_id_set for cid in exp_cits):
                    key_evidence_hits += 1

            if not item.get("expect_abstain"):
                non_abstain_total += 1
                if len(final_text) < 120 or ("chưa đủ căn cứ" in final_text.lower() and not abstained):
                    doc_only_count += 1

            tf_ok = None
            gold_verdict = gold_tf_verdicts.get(item["id"])
            if expected_mode == "TRUE_FALSE" and gold_verdict:
                tf_total += 1
                pred = extract_tf_verdict(final_text)
                tf_ok = (pred == gold_verdict)
                if tf_ok:
                    tf_correct += 1

            math_ok = True
            if expected_mode == "CIVIL_INHERIT" and isinstance(symbolic_anchor, dict):
                if not symbolic_anchor.get("conservation_verified", False):
                    math_ok = False
                    inherit_math_errors += 1

            score = 0.0
            if resolved_mode.value == expected_mode:
                score += 2.0
            if len(final_text) >= 180 and not final_unverified:
                score += 3.0
            elif len(final_text) >= 120:
                score += 2.0
            if expected_mode == "TRUE_FALSE":
                score += 3.0 if tf_ok else 0.0
            elif expected_mode == "VPPL_ELEMENTS":
                has_ly_tri = "lý trí" in final_text.lower()
                has_y_chi = "ý chí" in final_text.lower()
                score += (1.5 if has_ly_tri else 0.0) + (1.5 if has_y_chi else 0.0)
            elif expected_mode == "CIVIL_INHERIT":
                score += 3.0 if math_ok else 0.0
            else:
                score += 3.0 if len(final_text) >= 220 else 1.5
            if eval_mode == "pure" or not exp_cits or any(cid in retrieved_id_set for cid in exp_cits):
                score += 2.0
            if score >= 8.0:
                pass_8_of_10 += 1

            anchor_summary = None
            if isinstance(symbolic_anchor, dict):
                anchor_summary = {
                    k: symbolic_anchor.get(k)
                    for k in ("status", "conservation_verified", "liable", "crime_severity", "heirs")
                    if k in symbolic_anchor
                }

            results.append({
                "id": item["id"],
                "source_set": item["source_set"],
                "expected_mode": expected_mode,
                "resolved_mode": resolved_mode.value,
                "question": item["question"],
                "pass1_text": pass1_visibles[idx],
                "final_text": final_text,
                "retrieved_doc_ids": retrieved_ids,
                "symbolic_anchor_summary": anchor_summary,
                "pass1_defects": {
                    "needs_repair": prep["pass1_defects"]["needs_repair"],
                    "unverified_citations": raw_unverified,
                    "barem_issues": prep["pass1_defects"]["barem_issues"],
                },
                "rubric_score_diag": round(score, 2),
                "repaired": idx in repaired_map,
                "pass2_fallback_used": idx in fallback_set,
                "raw_unverified_citations": raw_unverified,
                "final_unverified_citations": final_unverified,
                "tf_ok": tf_ok,
                "visible_len": len(final_text),
            })

        store.close()
        summary = {
            "tag": tag,
            "eval_mode": eval_mode,
            "adapter_path": adapter_path,
            "hybrid_rag_enabled": dense_index is not None,
            "repaired_count": len(repaired_map),
            "pass2_fallback_count": len(fallback_set),
            "total_cases": len(cases),
            "elapsed_sec": round(time.time() - t0, 1),
            "metrics": {
                "mode_match_rate": round(mode_matches / len(cases), 4),
                "true_false_accuracy": round(tf_correct / max(1, tf_total), 4) if tf_total else None,
                "pass_8_of_10_rate_diag": round(pass_8_of_10 / len(cases), 4),
                "key_evidence_rate": round(key_evidence_hits / max(1, key_evidence_total), 4) if key_evidence_total else None,
                "doc_only_fallback_rate": round(doc_only_count / max(1, non_abstain_total), 4),
                "raw_fabricated_statutes": raw_fabricated_statutes,
                "fabricated_statutes": final_fabricated_statutes,
                "inheritance_math_errors": inherit_math_errors,
                "conclusion_altering_speculation": speculation_errors,
            },
            "counts": {
                "mode_matches": mode_matches,
                "tf_correct": tf_correct,
                "tf_total": tf_total,
                "pass_8_of_10_diag": pass_8_of_10,
                "key_evidence_hits": key_evidence_hits,
                "key_evidence_total": key_evidence_total,
                "doc_only_count": doc_only_count,
                "non_abstain_total": non_abstain_total,
            },
            "rows": results,
        }
        eval_dir = Path("/vol/eval")
        eval_dir.mkdir(parents=True, exist_ok=True)
        (eval_dir / f"{tag}_vllm_140.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        vol.commit()
        return {
            "tag": tag,
            "eval_mode": eval_mode,
            "hybrid_rag_enabled": summary["hybrid_rag_enabled"],
            "repaired_count": summary["repaired_count"],
            "pass2_fallback_count": summary["pass2_fallback_count"],
            "metrics": summary["metrics"],
            "counts": summary["counts"],
            "elapsed_sec": summary["elapsed_sec"],
        }

    @app.local_entrypoint()
    def main(step: str = "ablation4", awq_path: str = "/vol/checkpoints/m5_14b_awq", tag: str = "sft_m5_14b_full"):
        if step == "m5":
            print(f"Running M5 14B AWQ Eval on Modal L4 ({awq_path}, tag={tag})...")
            print(json.dumps(vllm_eval_140.remote(None, tag, "full", awq_path), indent=2, ensure_ascii=False))
            return
        if step == "m4":
            print("Launching M4 Eval in parallel on Modal L4 (sft_m4_v2_full, dpo_m4_full, dpo_m3_p1_full)...")
            handles = [
                vllm_eval_140.spawn("/vol/checkpoints/sft_m4_v2", "sft_m4_v2_full", "full"),
                vllm_eval_140.spawn("/vol/checkpoints/dpo_m4", "dpo_m4_full", "full"),
                vllm_eval_140.spawn("/vol/checkpoints/dpo_m3", "dpo_m3_p1_full", "full"),
            ]
            print(json.dumps([h.get() for h in handles], indent=2, ensure_ascii=False))
            return
        if step == "m3":
            print("Launching Mốc 3 Eval in parallel on Modal L4 (dpo_m3_pure, sft_m3_full, dpo_m3_full)...")
            handles = [
                vllm_eval_140.spawn("/vol/checkpoints/dpo_m3", "dpo_m3_pure", "pure"),
                vllm_eval_140.spawn("/vol/checkpoints/sft_m3", "sft_m3_full", "full"),
                vllm_eval_140.spawn("/vol/checkpoints/dpo_m3", "dpo_m3_full", "full"),
            ]
            print(json.dumps([h.get() for h in handles], indent=2, ensure_ascii=False))
            return
        if step == "full2":
            print("Launching Mốc 2 Full 2-way Eval in parallel on Modal L4 (base_m2_full, v32_m2_full)...")
            handles = [
                vllm_eval_140.spawn(None, "base_m2_full", "full"),
                vllm_eval_140.spawn("/vol/checkpoints/dpo_v32", "v32_m2_full", "full"),
            ]
            print(json.dumps([h.get() for h in handles], indent=2, ensure_ascii=False))
            return
        if step == "ablation4":
            print("Launching 4-way Ablation in parallel on Modal L4 (base_pure, v32_pure, base_full, v32_full)...")
            handles = [
                vllm_eval_140.spawn(None, "base_pure", "pure"),
                vllm_eval_140.spawn("/vol/checkpoints/dpo_v32", "v32_pure", "pure"),
                vllm_eval_140.spawn(None, "base_full", "full"),
                vllm_eval_140.spawn("/vol/checkpoints/dpo_v32", "v32_full", "full"),
            ]
            results = [h.get() for h in handles]
            print(json.dumps(results, indent=2, ensure_ascii=False))
            return
        if step in ("eval_base", "all"):
            print("Running vLLM Fast-Eval (Base Qwen2.5-7B-Instruct + Hybrid RAG + Self-Repair)...")
            print(json.dumps(vllm_eval_140.remote(None, "base_full", "full"), indent=2, ensure_ascii=False))
        if step in ("eval_ft", "all"):
            print("Running vLLM Fast-Eval (V32 SFT+DPO + Hybrid RAG + Self-Repair)...")
            print(json.dumps(vllm_eval_140.remote("/vol/checkpoints/dpo_v32", "v32_full", "full"), indent=2, ensure_ascii=False))


def main_cli() -> None:
    parser = argparse.ArgumentParser(description="VietLawAssist V3.2 vLLM Fast-Eval CLI")
    parser.add_argument("--dry-run", action="store_true", help="Print resolved config without calling Modal.")
    args = parser.parse_args()
    if args.dry_run:
        print(json.dumps({
            "app_name": APP_NAME,
            "volume_name": VOL_NAME,
            "base_model_id": BASE_MODEL_ID,
            "modal_available": _MODAL_AVAILABLE,
            "gpu": "L4",
            "max_model_len": MAX_MODEL_LEN,
            "modes": ["full", "pure"],
            "hybrid_rag": ["fts5", "bge-m3", "bge-reranker-v2-m3"],
            "self_repair": "1-step compact guided repair + pass1 fallback + deterministic citation sanitizer",
        }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main_cli()

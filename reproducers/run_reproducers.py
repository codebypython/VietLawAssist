#!/usr/bin/env python3
"""VietLawAssist Unified — Master Diagnostic & Verification Suite (V3 Overhaul Audit).

Executes both the Positive Verification Suite (proving all 24 fixed defects are resolved)
and the Negative Defect Demonstration Suite (proving the 3 remaining architectural caveats),
outputting an unassailable, ANSI-styled forensic audit benchmark.

Usage:
    python reproducers/run_reproducers.py
    pytest reproducers/run_reproducers.py
"""

import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

# Reconfigure stdout for UTF-8 on Windows consoles
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

# Ensure project root is in sys.path
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

# Import verification tests
from reproducers.test_verify_resolved_fixes import (
    test_verify_d3_mcp_config_updated as _v_d3,
    test_verify_d4_all_gold_articles_present_in_corpus as _v_d4,
    test_verify_d5_intent_booster_domain_safety as _v_d5,
    test_verify_d6_multi_article_and_code_boost as _v_d6,
    test_verify_d7_integer_overflow_safety as _v_d7,
    test_verify_d8_top_k_clamping as _v_d8,
    test_verify_d9_d10_clean_tokenizer_and_token_preservation as _v_d10,
    test_verify_e1_dieu_644_minor_and_parents as _v_e1,
    test_verify_e2_net_estate_calculation as _v_e2,
    test_verify_e3_zero_division_safety as _v_e3,
    test_verify_e4_pow_dos_mitigation as _v_e4,
    test_verify_e5_syntax_support_in_ast as _v_e5,
    test_verify_e7_e8_guardrail_unintentional_fault_preservation as _v_e7,
    test_verify_e9_criminal_age_solver_full as _v_e9,
    test_verify_e11_prompt_templates_integrated as _v_e11,
    test_verify_a1_cors_configuration as _v_a1,
    test_verify_a2_async_event_loop_threadpool as _v_a2,
    test_verify_a3_honest_404_for_missing_7b as _v_a3,
    test_verify_a5_session_buffer_lru as _v_a5,
    test_verify_a8_load_testing_infrastructure as _v_a8,
    test_verify_a11_notebook_reads_trainer_state as _v_a11_nb,
    test_verify_a11_full_figure_generator_real_logs as _v_a11_fig,
    test_verify_a12_frontend_hardening as _v_a12,
    test_verify_n1_no_double_asterisk_in_guardrail as _v_n1,
)

# Import remaining defect demonstration tests
from reproducers.test_reproduce_remaining_defects import (
    test_reproduce_d1_feature_hashing_and_no_faiss as _rem_d1,
    test_reproduce_d2_fts5_table_unused as _rem_d2,
    test_reproduce_n2_7b_gguf_file_missing_on_disk as _rem_n2,
)


@dataclass
class DiagnosticItem:
    item_id: str
    subsystem: str
    title: str
    category: str
    test_fn: Callable


VERIFIED_FIXES_REGISTRY = [
    DiagnosticItem("D3", "MCP Tooling", "mcp_config.json Points to Unified Law DB (120 Articles)", "VERIFIED_FIXED", _v_d3),
    DiagnosticItem("D4", "Data Corpus", "100% Gold Articles Synced in SQLite (120/120)", "VERIFIED_FIXED", _v_d4),
    DiagnosticItem("D5", "Data Retrieval", "Intent Booster Cross-Domain Collision Eliminated", "VERIFIED_FIXED", _v_d5),
    DiagnosticItem("D6", "Data Retrieval", "Multi-Article & Law-Code-Aware Boost Active", "VERIFIED_FIXED", _v_d6),
    DiagnosticItem("D7", "Guardrails", "Integer Overflow Safe in CitationGuardrail", "VERIFIED_FIXED", _v_d7),
    DiagnosticItem("D8", "Data Retrieval", "Negative top_k Safe Clamping (Zero Leak)", "VERIFIED_FIXED", _v_d8),
    DiagnosticItem("D9/10", "Data Retrieval", "Clean Tokenizer & Single Character Preservation", "VERIFIED_FIXED", _v_d10),
    DiagnosticItem("E1", "Core Reasoning", "Dieu 644 BLDS Full Protection (Spouse/Minors/Parents)", "VERIFIED_FIXED", _v_e1),
    DiagnosticItem("E2", "Core Reasoning", "Accurate Net Estate Arithmetic (Zero 28.5% Error)", "VERIFIED_FIXED", _v_e2),
    DiagnosticItem("E3", "Core Reasoning", "Zero Heirs Division By Zero Handled Gracefully", "VERIFIED_FIXED", _v_e3),
    DiagnosticItem("E4", "AST Sandbox", "Unbounded Pow Exponentiation DoS Mitigated", "VERIFIED_FIXED", _v_e4),
    DiagnosticItem("E5/6", "AST Sandbox", "Valid Syntax (Subscript/AugAssign) & Depth Limit", "VERIFIED_FIXED", _v_e5),
    DiagnosticItem("E7/8", "Guardrails", "Unintentional Fault Preserved & Safe Block Assembly", "VERIFIED_FIXED", _v_e7),
    DiagnosticItem("E9", "Legal Solvers", "CriminalAgeSolver Active & Integrated with ModelRegistry", "VERIFIED_FIXED", _v_e9),
    DiagnosticItem("E11", "Core Reasoning", "prompt_templates.py Integrated as Single Source of Truth", "VERIFIED_FIXED", _v_e11),
    DiagnosticItem("A1", "Backend Serving", "CORS ALLOWED_ORIGINS Whitelisted (RFC 6454 Clean)", "VERIFIED_FIXED", _v_a1),
    DiagnosticItem("A2", "Backend Serving", "Async Event Loop Protected via asyncio.to_thread", "VERIFIED_FIXED", _v_a2),
    DiagnosticItem("A3", "Backend Serving", "Transparent HTTP 404 for Missing 7B (No Masquerade)", "VERIFIED_FIXED", _v_a3),
    DiagnosticItem("A5", "Backend Serving", "SessionBuffer LRU Eviction & TTL (No RAM Leak)", "VERIFIED_FIXED", _v_a5),
    DiagnosticItem("A8", "Load Testing", "Locust Performance Testing Suite Installed (2 Files)", "VERIFIED_FIXED", _v_a8),
    DiagnosticItem("A11-A", "MLOps / Pipeline", "Notebook Cell 6 Uses Real trainer_state.json Logs", "VERIFIED_FIXED", _v_a11_nb),
    DiagnosticItem("A11-B", "MLOps / Pipeline", "Figure Generator Uses Real Checkpoints (No exp() Mock)", "VERIFIED_FIXED", _v_a11_fig),
    DiagnosticItem("A12", "Frontend UI", "50ms Render Throttling & React ErrorBoundary", "VERIFIED_FIXED", _v_a12),
    DiagnosticItem("N1", "Guardrails", "Double Asterisk Formatting Glitch Cleared ('* Mặt chủ quan:')", "VERIFIED_FIXED", _v_n1),
]

REMAINING_DEFECTS_REGISTRY = [
    DiagnosticItem("D1", "Data Retrieval", "Dense Vector is MD5/SHA256 Feature Hash (No Real FAISS)", "CONFIRMED_DEFECT", _rem_d1),
    DiagnosticItem("D2", "Data Retrieval", "SQLite FTS5 Table Abandoned in Favor of RAM BM25", "CONFIRMED_DEFECT", _rem_d2),
    DiagnosticItem("N2", "Model Serving", "qwen2.5-7b-vietlaw-q4_k_m.gguf Weights File Missing Locally", "CONFIRMED_DEFECT", _rem_n2),
]


def run_all_diagnostics() -> bool:
    """Run all verification tests and remaining defect proofs."""
    print("\n" + "=" * 95)
    print(" VIETLAWASSIST UNIFIED -- MASTER FORENSIC DIAGNOSTIC & RE-AUDIT SUITE (V3)")
    print(" Standards: The Iron Law (NEXUS Governance) | TDD First | DUT Golden Barem 10/10")
    print("=" * 95)

    start_all = time.perf_counter()

    # Part 1: Verified Fixes
    print("\n[PART 1: VERIFIED RESOLUTIONS & PRODUCTION HARDENING (24 CRITICAL/HIGH FIXES)]")
    print(f"{'ID':<8} {'Subsystem':<18} {'Status':<16} {'Resolution Title':<50}")
    print("-" * 95)
    v_passed = 0
    for item in VERIFIED_FIXES_REGISTRY:
        try:
            item.test_fn()
            v_passed += 1
            print(f"{item.item_id:<8} {item.subsystem:<18} {'[RESOLVED]':<16} {item.title:<50}")
        except Exception as e:
            print(f"{item.item_id:<8} {item.subsystem:<18} {'[REGRESSION]':<16} {item.title:<50}")
            print(f"      |__ ERROR: {type(e).__name__}: {e}")

    # Part 2: Remaining & New Defect Proofs
    print("\n[PART 2: REMAINING ARCHITECTURAL CAVEATS & NEW FINDINGS (3 PROVEN DEFECTS)]")
    print(f"{'ID':<8} {'Subsystem':<18} {'Status':<16} {'Defect Description':<50}")
    print("-" * 95)
    r_passed = 0
    for item in REMAINING_DEFECTS_REGISTRY:
        try:
            item.test_fn()
            r_passed += 1
            print(f"{item.item_id:<8} {item.subsystem:<18} {'[PROVEN DEFECT]':<16} {item.title:<50}")
        except Exception as e:
            print(f"{item.item_id:<8} {item.subsystem:<18} {'[NOT PROVEN]':<16} {item.title:<50}")
            print(f"      |__ ERROR: {type(e).__name__}: {e}")

    total_elapsed = time.perf_counter() - start_all
    print("-" * 95)
    print(f"Summary: {v_passed}/{len(VERIFIED_FIXES_REGISTRY)} Fixes Verified | {r_passed}/{len(REMAINING_DEFECTS_REGISTRY)} Defects Proven | Time: {total_elapsed:.2f}s")
    print("=" * 95 + "\n")

    return v_passed == len(VERIFIED_FIXES_REGISTRY) and r_passed == len(REMAINING_DEFECTS_REGISTRY)


def test_suite_all_diagnostics_pass():
    """Pytest entrypoint."""
    assert run_all_diagnostics()


if __name__ == "__main__":
    success = run_all_diagnostics()
    sys.exit(0 if success else 1)

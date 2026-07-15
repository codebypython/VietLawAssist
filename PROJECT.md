# Project: VietLawAssist Unified System X-Ray Observability & Autonomous Operations

## Architecture
- **Observability Dashboard Subsystem**: FastAPI/Uvicorn server (`observability/server.py`) on port 8099 exposing REST, SSE (`/api/observer/stream`), telemetry queries, system topology, and hardware/network/token/agent monitors.
- **Autonomous Fine-Tune Loop Subsystem**: State-machine supervisor (`academic_governance/scripts/autonomous_loop/loop_supervisor.py`) coordinating:
  1. Hardware preflight (`hardware_preflight.py`)
  2. Holdout benchmark locking (`holdout_manager.py`)
  3. Anti-leakage data enrichment (`data_enrichment.py`)
  4. Remote Kaggle QLoRA / Local safe trainer dispatch (`kaggle_runner.py`, `local_trainer.py`)
  5. 2-Tier CLI evaluation (`cli_evaluator.py`)
  6. Hermes worker remediation or candidate model promotion
- **Telemetry & Event Ingestion Pipeline**: Decoupled append-only JSONL event sink (`academic_governance/loop_runs/telemetry_events.jsonl`) consumed by the Observability Console and broadcasted via SSE to the dashboard.
- **Resource Control & Graceful Termination**: Handling Kaggle API credential presence vs missing fallback, quota throttling (RPM/RPD), cycle/time limits, and graceful shutdown signal traps.

## Feature Inventory
| # | Feature | Description | Milestone | Source |
|---|---------|-------------|-----------|--------|
| F1 | Telemetry Sink Path Unification | Fix `telemetry_sink.py` path resolution so `telemetry_events.jsonl` correctly points to the root `academic_governance/loop_runs/` directory for unified dashboard consumption | M1 | Explorer 3 Survey |
| F2 | System X-Ray Dashboard Launch | Launch and maintain `observability/server.py` on loopback port 8099, verify HTTP 200 on `/health` and live SSE on `/api/observer/stream` | M1 | ORIGINAL_REQUEST §R1, Explorer 1 Survey |
| F3 | Hardware Preflight & Holdout Lock Verification | Execute hardware preflight and verify SHA-256 integrity of frozen holdout dataset (25 questions, 0 train/val leakage) | M2 | ORIGINAL_REQUEST §R2, Explorer 2 Survey |
| F4 | Anti-Leakage Data Enrichment Execution | Execute data enrichment pipeline with 3-tier anti-leakage filter (MD5, 5-gram Jaccard, TF cosine) | M2 | ORIGINAL_REQUEST §R2, Explorer 2 Survey |
| F5 | Kaggle Auth Auto-Detection & Local Fallback | Auto-detect Kaggle API credentials; if absent or unauthenticated, execute seamless local fallback / safe training simulation without unhandled crash | M2 | ORIGINAL_REQUEST §R3, Explorer 2 & 3 Survey |
| F6 | 2-Tier Barem & Citation Guardrail Evaluation | Run CLI evaluation against DUT gold barem and citation precision threshold (>= 0.90) | M2 | ORIGINAL_REQUEST §R2, Explorer 2 Survey |
| F7 | Live Telemetry Streaming & Dashboard Verification | Verify that autonomous loop events are ingested and visualized in real time on dashboard port 8099 | M3 | ORIGINAL_REQUEST §R1, Acceptance Criteria |
| F8 | Quota & Resource Limit Handling & Graceful Shutdown | Monitor resource usage/time budget/quota limits, ensure clean termination, state persistence in `loop_state.json` and cleanup of background processes | M3 | ORIGINAL_REQUEST §R3, Acceptance Criteria |
| F9 | Forensic Integrity & E2E Acceptance Audit | Conduct comprehensive forensic audit confirming authentic execution, zero fake telemetry, zero LaTeX violations, and Swiss typography compliance | M3 | Hiến pháp hệ thống, Acceptance Criteria |

## Milestones
| # | Name | Scope | Dependencies | Status |
|---|------|-------|-------------|--------|
| 1 | M1: Telemetry Alignment & Dashboard Launch | Fix telemetry path divergence, launch Observability Server on port 8099, verify `/health` and collectors | none | DONE |
| 2 | M2: Autonomous Loop Execution & Fallback | Run loop supervisor through preflight, holdout, enrichment, Kaggle-vs-local fallback, and evaluation | M1 | DONE |
| 3 | M3: Telemetry Verification, Graceful Shutdown & Audit | Verify live telemetry on dashboard, test limit/quota stop, shutdown cleanly, conduct Review & Forensic Audit | M2 | DONE |

## Interface Contracts
### Loop Supervisor ↔ Observability Console
- Path: `academic_governance/loop_runs/telemetry_events.jsonl`
- Format: JSON Lines with schema:
  `{"timestamp": ISO8601, "event": str, "stage": str, "level": "INFO"|"WARN"|"ERROR", "data": dict}`
- State File: `academic_governance/loop_runs/loop_state.json`
- Dashboard Health: `GET http://127.0.0.1:8099/health` -> `{"status": "healthy", ...}` (HTTP 200)

## Code Layout
- `observability/server.py`: FastAPI server, port 8099
- `observability/config.py`: Environment configuration & secret redaction
- `observability/collectors/`: Hardware, network, tokens, agents collectors
- `engine/app/core/telemetry_sink.py`: Telemetry event logger
- `academic_governance/scripts/autonomous_loop/`: Autonomous loop scripts (supervisor, preflight, holdout, enrichment, runner, eval)

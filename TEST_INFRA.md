# E2E Test Infra: VietLawAssist Observability & Autonomous Operations

## Test Philosophy
- Opaque-box, requirement-driven verification of live system operations.
- Real terminal execution, zero mock of core acceptance criteria, zero fake telemetry.

## Feature Inventory
| # | Feature | Source | Tier 1 | Tier 2 | Tier 3 | Tier 4 |
|---|---------|--------|:------:|:------:|:------:|:------:|
| 1 | Dashboard Launch & /health HTTP 200 | ORIGINAL_REQUEST §R1 | ✓ | ✓ | ✓ | ✓ |
| 2 | Telemetry JSONL Emission & SSE Stream | ORIGINAL_REQUEST §R1 | ✓ | ✓ | ✓ | ✓ |
| 3 | Hardware Preflight & Holdout Lock | ORIGINAL_REQUEST §R2 | ✓ | ✓ | ✓ | ✓ |
| 4 | Data Enrichment & Anti-Leakage | ORIGINAL_REQUEST §R2 | ✓ | ✓ | ✓ | ✓ |
| 5 | Kaggle Auth Detection & Local Fallback | ORIGINAL_REQUEST §R3 | ✓ | ✓ | ✓ | ✓ |
| 6 | CLI Evaluator Barem & Citation Check | ORIGINAL_REQUEST §R2 | ✓ | ✓ | ✓ | ✓ |
| 7 | Graceful Shutdown & Process Cleanup | ORIGINAL_REQUEST §R3 | ✓ | ✓ | ✓ | ✓ |

## Test Architecture
- Test scripts: Python test runner and Pytest suites in `engine/tests/`.
- Verification methods: Live socket probe, HTTP GET /health, telemetry JSONL verification, process list inspection (`tasklist` / `netstat`).

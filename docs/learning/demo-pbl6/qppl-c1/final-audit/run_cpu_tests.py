from pathlib import Path
from tempfile import TemporaryDirectory
import pytest

import VietLawAssist_Cloud_V2.backend.app as app
import VietLawAssist_Cloud_V2.backend.qppl_rules as qppl
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
import VietLawAssist_Cloud_V2.symbolic.criminal_age_v2 as age

for module in (app, qppl):
    print(f"{module.__name__}.__file__={module.__file__}", flush=True)
    assert Path(module.__file__).resolve().is_relative_to(Path.cwd())

with TemporaryDirectory(prefix="qppl-c1-related-") as tmp:
    db = Path(tmp)/"runtime.db"
    assert build_vietlaw_db(db)["corpus_sha256"] == "f6f419e4a4245d468ac60d22badfa05d8c4a73c4232c951a2bdfb6d01cf4f562"

    age._DEFAULT_CORPUS_DB = db

    class RuntimeFixture:
        def pytest_collection_modifyitems(self, items):
            for item in items:
                if item.path.name == "test_backend_v2.py":
                    item.module._RUNTIME_CORPUS_DB = db

    raise SystemExit(pytest.main([
        "-q", "-ra", "--tb=short", "-p", "no:cacheprovider", "-k", "not test_abstain_hard_short_circuit_in_app_and_ablation",
        "engine/tests/test_cloud_v2_qppl_final_audit.py",
        "engine/tests/test_cloud_v2_qppl_c1_development.py",
        "engine/tests/test_cloud_v2_inheritance_continuation.py",
        "engine/tests/test_cloud_v2_inheritance_c_natural.py",
        "engine/tests/test_cloud_v2_legal_reliability.py",
        "engine/tests/test_cloud_v2_p605_legal_grounding.py",
        "VietLawAssist_Cloud_V2/tests/test_backend_v2.py",
        "VietLawAssist_Cloud_V2/tests/test_rag_citation_integrity.py",
        "VietLawAssist_Cloud_V2/tests/test_phase3b_hardening.py",
    ], plugins=[RuntimeFixture()]))

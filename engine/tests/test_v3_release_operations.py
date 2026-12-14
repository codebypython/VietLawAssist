"""Provenance checks for evidence supplied separately from the 352 held-out requests."""

import pytest

from engine.tests.test_v3_comparison import digest, release_payload
from research.v3.unified.comparison_contract import ReleaseInput
from research.v3.unified.dev_release import json_bytes


@pytest.fixture
def operations(tmp_path):
    from research.v3.unified import release_operations as ops

    data = release_payload()
    binding = {"manifest_sha256": digest("pkg")}
    proofs = {}
    stamp = dict(manifest_sha256=binding["manifest_sha256"], runtime_sha256=data["runtime_sha256"])
    proofs["ttl"] = dict(transport="volume", runtime_modules={k: digest(k) for k in ops.MODULES},
                         account_session={"status_1s_before_24h": 200, "status_at_24h": 401},
                         history_ttl={"dependent_rows_remaining": 0, "status_1s_before_day_30": 200,
                                      "status_at_day_30": 404},
                         restore=dict(lost_acknowledged_live_writes=0, artifact_sha256_matches=True,
                                      expired_content_restored=0))
    proofs["history_reconnect"] = dict(**stamp, acceptance_evidence=True, manifest_verified_before_and_after=True,
                                        chat_post_count=1, inference_count=1, saved_conversation_count=1,
                                        disconnected_after_server_completion=True, reply_recovered=True,
                                        same_reply_visible_after_reload=True)
    proofs["browser_e2e"] = dict(**stamp, acceptance_evidence=True, signed_in_after_restore=True, registration=True,
                                 manifest_verified_before_and_after=True, logout_revoked_session=True,
                                 cross_account_history_isolated=True, reopened_saved_answers=8, word_exports=8,
                                 pdf_exports=8, cases=[dict(mode=m, word_sha256=digest(m), pdf_sha256=digest(m+"pdf"),
                                                            request_id=m, pdf_pages=1) for m in ops.MODES])
    restore = data["operations"]["restore"]
    proofs["restore"] = dict(**stamp, provider="modal", acceptance_evidence=True, git_ok=True, lost_writes=0,
                            rto_minutes=52, local_sha256=restore["local_sha256"], cloud_sha256=restore["cloud_sha256"],
                            restored_sha256=restore["restored_sha256"], acknowledged_writes=10, restored_writes=10)
    for name in ops.SUITES:
        path = tmp_path / (name + ".log")
        path.write_bytes(b"12 passed in 24.0s")
        proofs[name] = dict(manifest_sha256=stamp["manifest_sha256"], check=name, git_revision="e" * 40,
                            passed=True, exit_code=0, log_sha256=digest(path.read_text()))
    files = {k.replace(".", "/") + ".py": {"sha256": digest(k)} for k in ops.MODULES}
    manifest = dict(source=dict(git_revision="e" * 40, worktree_dirty=False), files=files)

    def check():
        paths = {}
        for key, value in proofs.items():
            path = tmp_path / (key + ".json")
            path.write_bytes(json_bytes(value))
            paths[key] = str(path)
            data["operations"][key] = dict(data["operations"][key], report_sha256=digest(path.read_text(encoding="utf8")))
        return ops.verify(paths, ReleaseInput.model_validate(data), binding, manifest)

    return check, proofs


def test_checked_operations(operations):
    check, _ = operations
    check()


@pytest.mark.parametrize(("key", "change"), [
    ("browser_e2e", {"acceptance_evidence": False}), ("browser_e2e", {"cross_account_history_isolated": False}),
    ("browser_e2e", {"pdf_exports": 7}), ("browser_e2e", {"cases": []}),
    ("history_reconnect", {"saved_conversation_count": 2}), ("history_reconnect", {"inference_count": 2}),
    ("history_reconnect", {"acceptance_evidence": False}), ("restore", {"acknowledged_writes": 0}),
    ("restore", {"restored_writes": 9}), ("restore", {"rto_minutes": 61}), ("restore", {"git_ok": False}),
    ("restore", {"restored_sha256": digest("other")}), ("ttl", {"runtime_modules": {}}),
    ("ttl", {"account_session": {}}), ("regression_typecheck", {"exit_code": 2}),
    ("regression_frontend", {"passed": False}), ("build", {"git_revision": "d" * 40}),
    ("regression_backend", {"log_sha256": digest("other")}),
])
def test_rehashed_failure_cannot_be_approved_by_claiming_true(operations, key, change):
    check, proofs = operations
    proofs[key].update(change)
    with pytest.raises(ValueError):
        check()

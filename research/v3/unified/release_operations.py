"""Verify operational receipts against the live runtime and frozen package."""
from __future__ import annotations

from pathlib import Path

from .comparison import MODES
from .dev_matrix import PIN, object_at, pin_evidence, require

SUITES = ("regression_typecheck", "regression_backend", "regression_frontend", "build")
MODULES = ("VietLawAssist_Cloud_V2.backend.session_store", "VietLawAssist_Cloud_V2.deploy.campus_data",
           "VietLawAssist_Cloud_V2.deploy.dashboard", "VietLawAssist_Cloud_V2.deploy.pilot_accounts",
           "VietLawAssist_Cloud_V2.deploy.reader_sync")


def _ttl(document, manifest):
    hashes = {key: manifest["files"][key.replace(".", "/") + ".py"]["sha256"] for key in MODULES}
    restore = document["restore"]
    require(document["transport"] == "volume" and document["runtime_modules"] == hashes
            and document["account_session"] == {"status_1s_before_24h": 200, "status_at_24h": 401}
            and document["history_ttl"] == {"dependent_rows_remaining": 0, "status_1s_before_day_30": 200,
                                            "status_at_day_30": 404}
            and restore["artifact_sha256_matches"] is True and restore["expired_content_restored"] == 0
            and restore["lost_acknowledged_live_writes"] == 0, "Unverified session or history expiration")


def _browser(browser, history):
    cases = browser["cases"]
    require(all(item.get("manifest_verified_before_and_after") is True for item in (browser, history))
            and all(browser.get(key) is True for key in ("registration", "signed_in_after_restore",
                                                        "logout_revoked_session", "cross_account_history_isolated"))
            and all(browser.get(key) == 8 for key in ("reopened_saved_answers", "word_exports", "pdf_exports"))
            and len(cases) == len({row["request_id"] for row in cases}) == 8
            and set(MODES) == {row["mode"] for row in cases}
            and all(PIN.fullmatch(row["word_sha256"]) and PIN.fullmatch(row["pdf_sha256"])
                    and row["pdf_pages"] >= 1 for row in cases),
            "Expected eight browser modes, exports and cross-account checks")
    require(all(history.get(key) is True for key in ("disconnected_after_server_completion", "reply_recovered",
                                                   "same_reply_visible_after_reload"))
            and all(type(history.get(key)) is int and history[key] == 1
                    for key in ("chat_post_count", "inference_count", "saved_conversation_count")),
            "Request not recovered exactly once")


def verify(paths, data, binding, manifest):
    operations = data.operations
    require(manifest["source"]["worktree_dirty"] is False, "Dirty source checkout")
    documents = {}
    for key in (*SUITES, "ttl", "browser_e2e", "history_reconnect", "restore"):
        path = Path(paths[key])
        reference = getattr(operations, key)
        doc = object_at(path.parent, path.name, reference.report_sha256)
        documents[key] = doc
        if key == "ttl":
            _ttl(doc, manifest)
            continue
        require(doc["manifest_sha256"] == binding["manifest_sha256"], "Report for a different package")
        if key in SUITES:
            require(doc["check"] == key and doc["passed"] is True and type(doc["exit_code"]) is int
                    and doc["exit_code"] == 0 and doc["git_revision"] == manifest["source"]["git_revision"]
                    and doc["log_sha256"] == pin_evidence(path.with_suffix(".log")),
                    "Regression suite or build has failed or is unrelated")
        else:
            require(doc.get("acceptance_evidence") is True and not doc.get("synthetic_only")
                    and doc.get("runtime_sha256") == data.runtime_sha256, "Live runtime evidence required")
    _browser(documents["browser_e2e"], documents["history_reconnect"])
    restore = documents["restore"]
    expected = operations.restore.model_dump(exclude={"report_sha256"})
    require(restore["provider"] == "modal" and restore["git_ok"] is True
            and type(restore["acknowledged_writes"]) is int
            and 0 < restore["acknowledged_writes"] == restore["restored_writes"]
            and all(restore[k] == v for k, v in expected.items())
            and 0 < restore["rto_minutes"] <= 60 and restore["lost_writes"] == 0
            and restore["local_sha256"] == restore["cloud_sha256"] == restore["restored_sha256"],
            "Unverified restore or missing writes")

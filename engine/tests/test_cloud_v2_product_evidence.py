"""Run the evidence review tests under pytest as well as npm test."""

import shutil
import subprocess
from pathlib import Path

import pytest

FRONTEND = Path(__file__).resolve().parents[2] / "VietLawAssist_Cloud_V2" / "frontend"


@pytest.mark.parametrize(
    "spec",
    [
        "evidence.test.mjs",
        "source-snapshot.test.mjs",
        "legal-cautions.test.mjs",
        "stream.test.mjs",
        "article-lookup.test.mjs",
        "answer-origin.test.mjs",
        "source-only.test.mjs",
        "admin-stats.test.mjs",
        "history-order.test.mjs",
        "saved-reply.test.mjs",
        "reconnect.test.mjs",
        "navigation.test.mjs",
        "retention.test.mjs",
        "account-entry.test.mjs",
        "textbook298.test.mjs",
        "reader-state.test.mjs",
        "reader-sync.test.mjs",
    ],
)
def test_saved_legal_evidence(spec):
    node = shutil.which("node")
    if not node:
        pytest.skip("The product suite runs on a frontend runner with Node.js 22+")
    subprocess.run(
        [node, "--experimental-strip-types", "--test", f"tests/{spec}"],
        cwd=FRONTEND,
        check=True,
        timeout=30,
    )

"""Replay public product prompts against a local FastAPI checkout with generation OFF.

This checks transport, mode selection and which paths need generation. It does
not grade a model or legal correctness. Run from frontend with Python -B.
"""

import argparse
import json
import secrets
import shutil
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from answer_matrix_e2e import cases
from fastapi.testclient import TestClient

FRONT = Path(__file__).resolve().parents[1]


def run(folder, corpus, compare):
    from VietLawAssist_Cloud_V2.backend.app import create_app
    from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
    from VietLawAssist_Cloud_V2.deploy.modal_web import CloudLLMError

    class OfflineWorker:
        called = False

        async def check_ready(self):
            return {"ready": False}

        async def stream_chat(self, **kwargs):
            self.called = True
            raise CloudLLMError(
                "LLM_UNREACHABLE", "Mô hình đã tắt cho phép kiểm cục bộ."
            )
            yield  # This method must have the same async generator interface as the worker.

    database = folder / "corpus.db"
    shutil.copyfile(corpus, database)
    settings = CloudV2Settings(
        corpus_db_path=database,
        sessions_db_path=folder / "local.db",
        frontend_dist_dir=FRONT / "dist",
        load_neural_models=False,
        inheritance_follow_up=True,
        prefer_verified_civil=True,
        vllm_api_key="",
        vllm_base_url="http://127.0.0.1:1/v1",
        vllm_model="fixture",
    ).model_copy(update={"strict_study_scope": True, "request_timeout_sec": 80.0})
    worker = OfflineWorker()
    app = create_app(settings=settings, llm_client=worker)
    prompts = list(cases())
    assert len(prompts) == len({case.query for case in prompts}) == 80
    assert set(Counter(case.kind for case in prompts).values()) == {10}
    with TestClient(app) as client:
        for selected in [False, True] if compare else [False]:
            stats = defaultdict(Counter)
            mismatch = []
            for index, case in enumerate(prompts, 1):
                worker.called = False
                requested = case.mode if selected else "AUTO"
                with client.stream(
                    "POST",
                    "/api/v1/chat",
                    json={
                        "query": case.query,
                        "archetype_mode": requested,
                        "session_id": "sess_" + secrets.token_hex(32),
                        "stream": True,
                    },
                ) as response:
                    assert response.status_code == 200, (index, response.status_code)
                    frames = [
                        s[6:] for s in response.iter_lines() if s.startswith("data: ")
                    ]
                assert frames[-1] == "[DONE]", index
                events = [json.loads(s) for s in frames[:-1]]
                (t,) = [x["data"] for x in events if x["type"] == "telemetry"]
                body = "".join(x["content"] for x in events if x["type"] == "answer")
                assert body and "\ufffd" not in body, index
                if worker.called:
                    assert (
                        t["outcome"] == "error"
                        and t["warnings"]
                        and any(x["type"] == "error" for x in events)
                    ), index
                expected = case.mode if case.mode != "AUTO" else "GENERAL_THEORY"
                if requested != "AUTO":
                    assert t["mode"] == requested, (index, requested, t["mode"])
                if t["mode"] != expected:
                    mismatch.append(index)
                stats[case.kind][
                    (
                        t["mode"],
                        "requires generation" if worker.called else t["answer_source"],
                    )
                ] += 1
            print(
                "Selected mode" if selected else "AUTO",
                "with model deliberately disconnected",
            )
            for group, values in stats.items():
                print(group, dict(values))
            print(
                "SSE complete",
                sum(sum(v.values()) for v in stats.values()),
                "route differences",
                mismatch,
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-root", required=True, type=Path)
    parser.add_argument("--corpus", required=True, type=Path)
    parser.add_argument(
        "--compare",
        action="store_true",
        help="Repeat separately with the product mode selected",
    )
    args = parser.parse_args()
    sys.path.insert(0, str(args.engine_root.resolve(strict=True)))
    with tempfile.TemporaryDirectory() as folder:
        run(Path(folder), args.corpus.resolve(strict=True), args.compare)

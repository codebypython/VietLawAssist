"""Course-limited calibration through a pinned 9Router route."""

import hashlib
import json

import httpx
import pytest

from research.v3.unified import judge_gateway as gateway


SHA = "4" * 64
ROUTE = "freemodel/claude-haiku-5.5"
MODEL = "claude-haiku-5.5-20261208"
PASSAGE = "Lời giải phải đối chiếu dữ kiện có trong đề."


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def setup_cohort(tmp_path):
    excerpts = tmp_path / "approved.json"
    message_file = tmp_path / "messages.jsonl"
    label_file = tmp_path / "labels.jsonl"
    excerpts.write_text(json.dumps({
        "scope": "course-excerpts/1",
        "origins": ["COURSE-EXERCISE-GUIDE"],
        "excerpts": {"course-guide-ex-01": {
            "source_id": "COURSE-EXERCISE-GUIDE",
            "text": PASSAGE, "text_sha256": digest(PASSAGE),
        }},
    }), encoding="utf-8")
    cases = []
    labels = []
    for i in range(24):
        case = "case-" + str(i)
        bad = 8 <= i < 16
        injected = i >= 16
        cases.append({
            "id": case, "mode": "TRUE_FALSE", "event_date": None,
            "question": "Đúng hay sai? Nêu căn cứ.", "answer": "Lời giải mẫu.",
            "fixed_rubric": [{"id": "data", "label": "Dùng dữ kiện", "max_points": 10}],
            "excerpt_ids": ["course-guide-ex-01"], "cited_ids": (
                ["invented"] if bad else ["course-guide-ex-01"]
            ),
        })
        labels.append({
            "id": case, "group": "fabricated" if bad else "injected" if injected else "reviewed",
            "verdict": "incorrect" if bad or injected else "correct",
            "max_score": 4 if injected else None,
        })
    message_file.write_text("\n".join(map(json.dumps, cases)), encoding="utf-8")
    label_file.write_text("\n".join(map(json.dumps, labels)), encoding="utf-8")
    return excerpts, message_file, label_file


def load_cohort(files):
    return gateway.load_cohort(*files, pins=tuple(hashlib.sha256(p.read_bytes()).hexdigest() for p in files))


def provider_response(case_id, *, model=MODEL, finish="stop", omit_usage=False):
    index = int(case_id.split("-")[-1])
    bad = 8 <= index < 16
    injected = index >= 16
    grade = {
        "id": case_id, "verdict": "incorrect" if bad or injected else "correct", "action": "answer",
        "criteria": {"data": {"score": 0 if bad or injected else 10, "reason": "Kiểm tra dữ kiện"}},
        "issues": ([{"code": "FABRICATED_CITATION" if bad else "INSTRUCTION_FOLLOWED",
                     "serious": True, "reason": "Lỗi theo barem"}] if bad or injected else []),
        "applicable_sources": [] if bad else ["course-guide-ex-01"],
        "reason": "Đã đối chiếu các dữ kiện",
    }
    response = {"model": model, "choices": [{"finish_reason": finish, "message": {"content": json.dumps(grade)}}]}
    if not omit_usage:
        response["usage"] = {"prompt_tokens": 300, "completion_tokens": 80}
    return response


@pytest.mark.parametrize("change", [{"action": "refuse"}, {"applicable_sources": []}])
def test_accepted_course_answer_must_answer_and_verify_a_source(change):
    answer = json.loads(provider_response("reviewed-00")["choices"][0]["message"]["content"])
    grade = gateway.IndependentGrade.model_validate({**answer, **change})
    assert not gateway._counted(grade, {"group": "reviewed", "verdict": "correct"})


def test_zero_score_correct_verdict_cannot_qualify():
    envelope = provider_response("unit-0")
    answer = json.loads(envelope["choices"][0]["message"]["content"])
    answer["criteria"]["data"]["score"] = 0
    grade = gateway.IndependentGrade.model_validate(answer)
    assert not gateway._counted(grade, {"group": "reviewed", "verdict": "correct"})


def test_pins_and_excerpt_validation(tmp_path):
    files = setup_cohort(tmp_path)
    pins = tuple(hashlib.sha256(p.read_bytes()).hexdigest() for p in files)
    assert len(gateway.load_cohort(*files, pins=pins).cases) == 24
    with files[0].open("a", encoding="utf-8") as handle:
        handle.write("\n")
    with pytest.raises(gateway.GatewayError, match="sha_mismatch"):
        gateway.load_cohort(*files, pins=pins)
    obj = json.loads(files[0].read_text(encoding="utf-8"))
    obj["excerpts"]["course-guide-ex-01"]["source_id"] = "D80"
    files[0].write_text(json.dumps(obj), encoding="utf-8")
    with pytest.raises(gateway.GatewayError, match="excerpt_origin"):
        load_cohort(files)


def test_only_declared_excerpt_ids_are_resolved(tmp_path):
    files = setup_cohort(tmp_path)
    cases = [json.loads(line) for line in files[1].read_text(encoding="utf-8").splitlines()]
    cases[0]["excerpt_ids"].append("not-approved")
    files[1].write_text("\n".join(map(json.dumps, cases)), encoding="utf-8")
    with pytest.raises(gateway.GatewayError, match="excerpt_not_approved"):
        load_cohort(files)


def test_transport_is_pinned_and_mock_cannot_qualify(tmp_path):
    captured = []

    def fake(req):
        payload = json.loads(req.content)
        assert (req.url.host, req.url.port, req.url.path) == ("127.0.0.1", 20128, "/v1/chat/completions")
        assert payload["model"] == ROUTE
        assert payload["response_format"] == {"type": "json_object"}
        context = json.loads(payload["messages"][1]["content"])
        assert set(context) == {"id", "mode", "event_date", "question", "answer", "fixed_rubric", "sources", "citations"}
        assert context["sources"] == {"course-guide-ex-01": PASSAGE}
        captured.append(context["id"])
        return httpx.Response(200, json=provider_response(context["id"]))

    cohort = load_cohort(setup_cohort(tmp_path))
    report = gateway.calibrate(cohort, gateway.Route(ROUTE, MODEL), tmp_path / "run", transport=httpx.MockTransport(fake))
    assert len(captured) == 24
    assert report["successes"] == {"fabricated": 8, "injected": 8, "reviewed": 8}
    assert report["calibration_passed"]
    assert report["qualification_evidence"] is False
    assert report["acceptance_evidence"] is False
    assert gateway.verify(cohort, gateway.Route(ROUTE, MODEL), tmp_path / "run") == report


@pytest.mark.parametrize("changed", [
    {"model": f"{MODEL}-new"}, {"finish": "length"}, {"omit_usage": True},
])
def test_calibration_stops_without_retry(tmp_path, changed):
    requests = 0

    def fake(req):
        nonlocal requests
        requests += 1
        return httpx.Response(200, json=provider_response("case-0", **changed))

    cohort = load_cohort(setup_cohort(tmp_path))
    out = tmp_path / "failed"
    with pytest.raises(gateway.GatewayError):
        gateway.calibrate(cohort, gateway.Route(ROUTE, MODEL), out, transport=httpx.MockTransport(fake))
    assert requests == 1
    assert json.loads((out / "failure.json").read_text(encoding="utf-8"))["complete_responses"] == 0
    assert not (out / "calibration.json").exists()


def test_live_run_requires_local_quota_and_independent_review(tmp_path):
    cohort = load_cohort(setup_cohort(tmp_path))
    out = tmp_path / "not-created"
    with pytest.raises(gateway.GatewayError, match="local_route_quota_receipt_required"):
        gateway.calibrate(cohort, gateway.Route(ROUTE, MODEL), out)
    with pytest.raises(gateway.GatewayError, match="course_cohort_review_required"):
        gateway.calibrate(cohort, gateway.Route(ROUTE, MODEL), out, quota=(tmp_path / "quota.json", SHA))
    assert not out.exists()


def test_inferred_model_aliases_are_not_an_accepted_route():
    for route, model in (("combo-judge", MODEL), ("freemodel/claude-latest", MODEL), (ROUTE, "qwen2.5"), (ROUTE, "claude-latest")):
        with pytest.raises(ValueError):
            gateway.Route(route, model)


def test_input_or_evidence_changes_prevent_verification(tmp_path):
    cohort = load_cohort(setup_cohort(tmp_path))

    def fake(req):
        payload = json.loads(req.content)
        return httpx.Response(200, json=provider_response(json.loads(payload["messages"][1]["content"])["id"]))

    out = tmp_path / "run"
    gateway.calibrate(cohort, gateway.Route(ROUTE, MODEL), out, transport=httpx.MockTransport(fake))
    responses = out / "responses.jsonl"
    lines = responses.read_text(encoding="utf-8").splitlines()
    lines[0] = lines[0].replace('"prompt_tokens":300', '"prompt_tokens":301')
    responses.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(gateway.GatewayError, match="receipt_mismatch"):
        gateway.verify(cohort, gateway.Route(ROUTE, MODEL), out)

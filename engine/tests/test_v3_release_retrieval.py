from hashlib import sha256

import pytest

from research.v3.unified import release_retrieval as release
from research.v3.unified.comparison import MODES
from research.v3.unified.dev_release import json_bytes, jsonl_bytes
from research.v3.unified.retrieval_benchmark import summarize


def digest(raw):
    return sha256(raw).hexdigest()


def emit(path, document):
    raw = json_bytes(document)
    path.write_bytes(raw)
    return digest(raw)


def finish(document):
    rows = document["rows"]
    document["summary"] = summarize(rows)
    document["by_mode"] = {
        mode: summarize([row for row in rows if row["mode"] == mode])
        for mode in sorted(MODES)
    }


@pytest.fixture
def experiment(tmp_path, monkeypatch):
    manifest_pin = digest(b"manifest")
    inventory = {
        name: {"sha256": digest(name.encode())}
        for name in release.MEMBERS.values()
    }
    manifest = {"files": inventory, "runtime": {"neural_retrieval": False}}
    monkeypatch.setattr(release.stage_bundle, "verify", lambda package, pin: manifest if pin == manifest_pin else {})
    cases, qrels, rows = [], [], []
    for mode in MODES:
        for i in range(10):
            id_ = f"d80-{mode}-{i}"
            family = "fam-" + id_
            source = "BLDS2015:19" if i == 1 else f"course-{i}"
            doc = "BLDS2015_D19" if i == 1 else source
            base = {"id": id_, "family_id": family, "as_of": release.AS_OF, "required_sources": [source]}
            cases.append(dict(base, mode=mode, synthetic=True, split="development",
                              question="Đề thử", oracle={"action": "answer"}))
            qrels.append(dict(base, source_bindings={source: source},
                              unresolved_academic_sources=[], academic_source_sha256={}))
            rows.append({"id": id_, "mode": mode, "expected_action": "answer",
                         "required_sources": [source], "found_at_5": [source], "retained_in_prompt": [source],
                         "top_5": [doc], "required_at_runtime": [], "exact_expected": int(i == 1),
                         "exact_correct_edition": int(i == 1), "should_abstain": False,
                         "abstain_reason": "PASS_EVIDENCE", "retrieval_ms": 12.0 + i, "stage_ms": {}})
    frozen = {"DISPATCH": jsonl_bytes(cases), "QRELS": jsonl_bytes(qrels)}
    for key, value in frozen.items():
        (tmp_path / release.WITNESSES[key]).write_bytes(value)
        monkeypatch.setattr(release, key, digest(value))
    doc = {"schema": release.SCHEMA, "package_sha256": manifest_pin, "evaluation": "D80", "arm": "lexical",
           "mode_input": "labelled", "as_of": release.AS_OF, "device": None, "encoder_snapshot": None,
           "reranker_snapshot": None, "max_length": None, "cases_sha256": release.DISPATCH,
           "qrels_sha256": release.QRELS, "course_sha256": None, "prompt_profile": release.PROMPT_PROFILE,
           "rows": rows, **{key: inventory[name]["sha256"] for key, name in release.MEMBERS.items()}}
    finish(doc)
    path = tmp_path / "retrieval.json"
    pin = emit(path, doc)
    contract = release.Retrieval(explicit_total=8, explicit_matched=8, required_total=80, top5_found=80,
                                 packed_found=80, duration_ms=[row["retrieval_ms"] for row in rows],
                                 report_sha256=pin)
    return path, contract, manifest_pin, doc, tmp_path


def test_pinned_package_and_registered_roster_pass(experiment):
    path, contract, manifest, _, package = experiment
    assert release.verify(path, contract, package, manifest) is None


@pytest.mark.parametrize("member", ["course_sha256", "mode_input", "as_of", "cases_sha256", "qrels_sha256",
                                    "legal_sha256", "academic_sha256", "retriever_sha256", "topics_sha256",
                                    "packing_sha256", "package_sha256", "schema"])
def test_mismatched_runtime_and_data_rejected(experiment, member):
    path, contract, manifest, document, package = experiment
    document[member] = "wrong"
    contract = contract.model_copy(update={"report_sha256": emit(path, document)})
    with pytest.raises(ValueError):
        release.verify(path, contract, package, manifest)


@pytest.mark.parametrize("mutate", [
    lambda doc: doc["rows"][1].update(id=doc["rows"][0]["id"]),
    lambda doc: doc["rows"][0].update(mode="GENERAL_THEORY"),
    lambda doc: doc["rows"][0].update(top_5=["unrelated"] * 5),
    lambda doc: doc["rows"][0].update(found_at_5=["not-required"]),
    lambda doc: doc["rows"][0].update(retained_in_prompt=None),
    lambda doc: doc["rows"][0].update(required_sources=["fabricated"]),
    lambda doc: doc["rows"][0].update(found_at_5=[]),
    lambda doc: doc["rows"][0].update(should_abstain=True),
    lambda doc: doc["rows"][0].update(exact_correct_edition=1),
])
def test_inconsistent_rows_rejected_even_with_resummarized_report(experiment, mutate):
    path, contract, manifest, doc, package = experiment
    mutate(doc)
    if doc["rows"][0]["retained_in_prompt"] is not None:
        finish(doc)
    contract = contract.model_copy(update={"report_sha256": emit(path, doc)})
    with pytest.raises(ValueError):
        release.verify(path, contract, package, manifest)


def test_requires_sidecars_and_exact_derived_input(experiment):
    path, contract, manifest, doc, package = experiment
    submitted = contract.model_copy(update={"duration_ms": list(reversed(contract.duration_ms))})
    with pytest.raises(ValueError):
        release.verify(path, submitted, package, manifest)
    (path.parent / release.WITNESSES["QRELS"]).write_bytes(b"unrelated")
    with pytest.raises(ValueError):
        release.verify(path, contract, package, manifest)


def test_requires_aggregate_to_match_rows(experiment):
    path, contract, manifest, doc, package = experiment
    doc["summary"]["answer_cases"] -= 1
    submitted = contract.model_copy(update={"report_sha256": emit(path, doc)})
    with pytest.raises(ValueError):
        release.verify(path, submitted, package, manifest)

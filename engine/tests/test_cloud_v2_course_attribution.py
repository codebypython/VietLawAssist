"""Bind only the course material actually used by the final answer."""
import json
import sqlite3
import pytest
from engine.tests.cloud_corpus_fixture import build_pinned_corpus
from engine.tests.test_cloud_v2_qppl_final_audit import exchange

HEAD = ("Giả sử nguyên thủ do cử tri bầu theo nhiệm kỳ. Giải thích vì sao dữ kiện đó "
        "chưa đủ để suy ra nhà nước đơn nhất hay liên bang. Cần hỏi thêm gì về các đơn vị lãnh thổ?")
SCOPE = "Đúng hay sai? Mọi quan hệ xã hội đều là quan hệ pháp luật."
STATE = "TH_CH01_SEC05_STATE_FORMS"
RELATION = "TH_CH04_SEC03_QHPL_ELEMENTS"


@pytest.fixture(scope="module")
def law(tmp_path_factory):
    return build_pinned_corpus(tmp_path_factory.mktemp("course-refs") / "law.db")


@pytest.mark.parametrize("stream", [True, False])
@pytest.mark.parametrize("query,source", [(HEAD, STATE), (SCOPE, RELATION)])
def test_final_verified_course_is_distinct_from_statutory_citations(law, tmp_path, query, source, stream):
    response, stored, calls = exchange(law, tmp_path / "session.db", query=query, stream=stream, mode="AUTO")
    proof = response["telemetry"]["final_provenance"]
    assert calls == 0 and proof["answer_source"] == "evidence_rule"
    verified = proof["verified_parts"]
    assert verified["textbook_ids"] == [source]
    assert not verified["source_ids"]
    assert source in {hit["doc_id"] for hit in proof["textbook_hits"]}
    assert json.loads(stored["provenance_json"])["verified_parts"] == verified
    if not stream:
        assert response["provenance"]["verified_parts"] == verified


@pytest.mark.parametrize("query,source", [(HEAD, STATE), (SCOPE, RELATION)])
def test_modified_textbook_must_not_attest_answer(law, tmp_path, query, source):
    replica = tmp_path / "edited.db"
    with sqlite3.connect(law) as src, sqlite3.connect(replica) as dest:
        src.backup(dest)
        assert dest.execute("update textbook_chunks set content=content || ' Đã đính chính.' where chunk_id=?",
                            (source,)).rowcount == 1
    response, _, _ = exchange(replica, tmp_path / "session.db", query=query, stream=True, mode="AUTO")
    proof = response["telemetry"]["final_provenance"]
    assert not proof["verified_parts"].get("textbook_ids")
    assert proof["answer_source"] != "evidence_rule"


def test_examples_for_applications_do_not_leak_into_general_context():
    from VietLawAssist_Cloud_V2.backend.study_concepts import answer_study_concept, study_concept_context
    request = ("Theo lý luận về hình thức nhà nước, giải thích vì sao bầu nguyên thủ theo nhiệm kỳ "
               "chưa phân biệt được cấu trúc đơn nhất và cấu trúc liên bang.")
    standard = study_concept_context(request, "GENERAL_THEORY")
    assert "một hiến pháp chung cho toàn quốc" not in standard
    concrete = answer_study_concept(HEAD, "GENERAL_THEORY")
    assert "một hiến pháp chung cho toàn quốc" in concrete

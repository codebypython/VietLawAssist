"""Evidence-backed verdicts on the organisation of state power through V3."""
from datetime import date
from pathlib import Path
import os
import sqlite3
from contextlib import closing
from hashlib import file_digest

import pytest
from fastapi.testclient import TestClient

from engine.tests.test_v3_chat import Worker, body, db, server
from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.public_propositions import constitutional_powers
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore


DAY = date(2026, 12, 14)
UNITY = "Quyền lực nhà nước là thống nhất"
COORDINATION = (
    "có sự phối hợp, kiểm soát và phân công giữa các cơ quan nhà nước khi thực hiện "
    "quyền tư pháp, lập pháp và hành pháp"
)
SOURCE = "khoản 3 Điều 2 Hiến pháp 2013"
POSITIVE = f"Nhận định “{UNITY}, đồng thời {COORDINATION}” đúng hay sai? Cho ví dụ."
ACCEPTABLE = (
    f"Đúng.\nTheo {SOURCE}, quyền lực nhà nước thống nhất, được phân công, phối hợp "
    "và kiểm soát giữa các cơ quan nhà nước. Ví dụ, theo Điều 69 Hiến pháp 2013, Quốc hội "
    "thực hiện quyền lập hiến và lập pháp. Theo Điều 102 Hiến pháp 2013, Tòa án nhân dân "
    "xét xử và thực hiện quyền tư pháp."
)
WRONG = ACCEPTABLE.replace("Đúng.", "Sai.", 1)


@pytest.fixture(scope="module")
def verified_corpus(db):
    corpus = Path(os.environ.get("VLA_V2_CIVIL_LEGAL_DB", db))
    if corpus != db:
        with corpus.open("rb") as stream:
            # The two additive snapshots preserve these constitutional articles.
            # They add traffic Article 11 and then family-law Article 66.
            assert file_digest(stream, "sha256").hexdigest() in {
                "0f395cb7c200b144c40ee7f6f884d17dd56eff49ebe85f8331e7732754765460",
                "906d7f38e982b671e23fac3763ac27819b232e9dd0026b2164c904581e3adbc4",
                "029d49e31d3585931e571df5bd89edbd71736735ded5dc45710d2e7cdbe9130b",
            }
    else:
        # Mirror the provenance fields carried by the dated official edition.
        # Public stage runs point at the actual signed snapshot above.
        with closing(sqlite3.connect(corpus)) as conn:
            conn.execute(
                "UPDATE articles SET verification_status = 'verified_official', verification_source = ? "
                "WHERE id IN ('HP2013_D2', 'HP2013_D69', 'HP2013_D102')",
                ("https://example.org/unit-fixture",),
            )
            conn.commit()
    return corpus


@pytest.fixture(scope="module")
def article(verified_corpus):
    with CorpusStore(verified_corpus) as store:
        return store.get_doc_by_id("HP2013_D2")


@pytest.mark.parametrize(("question", "verdict"), [
    (POSITIVE, "ĐÚNG"),
    (f"Đúng hay sai? Theo {SOURCE}, {UNITY}. Giải thích.", "ĐÚNG"),
    (f"Đúng hay sai: {SOURCE} quy định {UNITY} và {COORDINATION}.", "ĐÚNG"),
    (f"Nhận định {UNITY} nhưng không {COORDINATION} đúng hay sai?", "SAI"),
    (f"Đúng hay sai? {UNITY.replace('là thống nhất', 'không thống nhất')}, {COORDINATION}.", "SAI"),
    ("Đúng hay sai? Quyền lực nhà nước được phân chia thành ba quyền độc lập tuyệt đối.", "SAI"),
    ("Đúng hay sai? Một cơ quan nhà nước duy nhất thực hiện cả ba quyền tư pháp, lập pháp và hành pháp.", "SAI"),
    (f"Đúng hay sai? Vì {UNITY} nên một cơ quan nhà nước thực hiện toàn bộ ba quyền "
     "lập pháp, hành pháp, tư pháp.", "SAI"),
])
def test_operative_rule_preserves_conjunction_and_negation(article, question, verdict):
    finding = constitutional_powers(question, as_of=DAY)
    answer = finding.render([article])
    assert answer.splitlines()[0] == verdict + "."
    assert finding.references == ("HP2013_D2",)
    assert SOURCE.casefold() in answer.casefold()
    assert "Ví dụ" in answer and "xét xử" in answer


@pytest.mark.parametrize("question", [
    POSITIVE.replace("đồng thời", "hoặc"),
    POSITIVE.replace(UNITY, "Không phải quyền lực nhà nước không thống nhất"),
    f"Đúng hay sai? Theo Luật Tổ chức Quốc hội 2014, {UNITY}.",
    POSITIVE.replace("phối hợp, kiểm soát và phân công", "phân công, phối hợp và phối hợp"),
    POSITIVE.replace("tư pháp, lập pháp và hành pháp", "tư pháp, lập pháp và tư pháp"),
    POSITIVE.replace("các cơ quan nhà nước", "các tổ chức ngoài nhà nước"),
    POSITIVE.replace("có sự phối hợp", "chỉ có sự phối hợp"),
    POSITIVE.replace("Cho ví dụ.", "Có thể hủy một bản án như thế nào?"),
    f"Đúng hay sai? Theo Hiến pháp 1992, {UNITY}.",
    f"Đúng hay sai? Theo khoản 2 Điều 2 Hiến pháp 2013, {UNITY}.",
    f"Đúng hay sai? Theo khoản 3 Điều 2 Hiến pháp 2013 và Điều 102 Hiến pháp 2013, {UNITY}.",
    f"Đúng hay sai? {UNITY} nếu được Quốc hội quyết định.",
    f"Đúng hay sai? {UNITY} trong vụ tranh chấp giữa hai cơ quan.",
    "Đúng hay sai? Một cơ quan nhà nước thực hiện đồng thời quyền lập pháp và quyền hành pháp.",
    "Đúng hay sai? Một cơ quan nhà nước có quyền kiểm soát mọi quyết định của cơ quan còn lại.",
])
def test_different_legal_issues_or_scope_are_left_to_retrieval(question):
    assert constitutional_powers(question, as_of=DAY) is None


def test_only_active_unique_exact_corpus_article_supports_the_rule(article):
    assert constitutional_powers(POSITIVE, as_of=date(2013, 12, 31)) is None
    finding = constitutional_powers(POSITIVE, as_of=DAY)
    assert finding.render([article])
    assert finding.render([]) is None
    assert finding.render([article, article]) is None
    for update in (
        {"is_active": False},
        {"law_code": "BLDS2015"},
        {"article_number": 3},
        {"effective_date": "2013-01-01"},
        {"content": article.content.replace("kiểm soát", "phân quyền")},
        {"content": article.content.split("3.")[0]},
    ):
        assert finding.render([article.model_copy(update=update)]) is None


def test_institutional_example_uses_both_verified_texts(article, verified_corpus):
    with CorpusStore(verified_corpus) as store:
        institution_docs = [store.get_doc_by_id(doc_id).model_copy(update={
            "verification_status": "verified_official", "verification_source": "https://example.org/unit-fixture",
        }) for doc_id in ("HP2013_D69", "HP2013_D102")]
    evidence = [article, *institution_docs]
    finding = constitutional_powers(POSITIVE, as_of=DAY, evidence=evidence)
    rendered = finding.render(evidence)
    assert set(finding.references) == {"HP2013_D2", "HP2013_D69", "HP2013_D102"}
    assert "Quốc hội thực hiện quyền lập hiến" in rendered
    assert "Điều 69" in rendered and "Điều 102" in rendered
    for lacking in ([article, institution_docs[0]], [article, institution_docs[1]], [
        article, institution_docs[0], institution_docs[1].model_copy(update={"verification_source": None}),
    ]):
        fallback = constitutional_powers(POSITIVE, as_of=DAY, evidence=lacking)
        assert fallback.references == ("HP2013_D2",)
        assert "Điều 69" not in fallback.render(lacking)


@pytest.mark.parametrize(("drafts", "calls", "source"), [
    ([ACCEPTABLE], 1, "llm"),
    ([WRONG, ACCEPTABLE], 2, "llm_repaired"),
    ([WRONG, WRONG], 2, "evidence_rule"),
])
def test_model_first_app_compares_headline_before_delivery(
    server, verified_corpus, tmp_path, drafts, calls, source,
):
    worker = Worker()
    worker.drafts = list(drafts)
    settings = CloudV2Settings(
        corpus_db_path=verified_corpus, sessions_db_path=tmp_path / "model-first.db", v3_enabled=True,
        v3_tokenizer_path=tmp_path, model_first=True,
    )
    with TestClient(create_app(settings=settings, llm_client=worker)) as client:
        response = client.post("/api/v1/chat", json=body(POSITIVE, archetype_mode="AUTO", as_of=DAY.isoformat()))
        assert response.status_code == 200
        result = response.json()
        telemetry = result["telemetry"]
        assert result["mode"] == "TRUE_FALSE"
        assert len(worker.calls) == calls, telemetry
        assert telemetry["model_attempted"]
        assert telemetry["answer_source"] == source, telemetry
        assert result["answer"].casefold().startswith("đúng.")
        assert WRONG not in result["answer"]
        assert "HP2013_D2" in result["provenance"]["verified_parts"]["source_ids"]
        assert client.app.state.session_store.get_session_turns(result["session_id"])[-1]["content"] == result["answer"]
        if source == "evidence_rule":
            assert telemetry["model_fallback"]
        if source == "llm_repaired":
            assert telemetry["self_repair_succeeded"]

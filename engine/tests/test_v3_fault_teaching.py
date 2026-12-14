"""Check explicit teaching assertions about the two forms of unintentional fault."""
from datetime import date
import sqlite3

import pytest

from VietLawAssist_Cloud_V2.backend.fault_review import fault_teaching_issue
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from engine.tests.cloud_corpus_fixture import build_pinned_corpus
from engine.tests.test_cloud_v2_qppl_final_audit import exchange


WHEN = date(2026, 12, 14)
QUESTION = "So sánh lỗi vô ý do cẩu thả và vô ý vì quá tự tin bằng tình huống khác nhau."
NEGLIGENCE = "Vô ý do cẩu thả: An không lường trước hậu quả dù phải và có thể thấy trước."
OVERCONFIDENCE = "Vô ý vì quá tự tin: Bình đã thấy trước hậu quả nhưng tin có thể ngăn ngừa."
WRONG = "Vô ý do cẩu thả: An đã thấy trước nguy cơ nhưng cho rằng hậu quả sẽ không xảy ra."


@pytest.fixture(scope="module")
def article(tmp_path_factory):
    path = build_pinned_corpus(tmp_path_factory.mktemp("fault-corpus") / "corpus.db")
    with sqlite3.connect(path) as db:
        db.row_factory = sqlite3.Row
        article = db.execute(
            """SELECT id AS doc_id, 'article' AS doc_type, title, content, law_code,
                      article_number, effective_date, verification_status,
                      verification_source, is_active
               FROM articles WHERE id = ?""",
            ("BLHS2015_D11",),
        ).fetchone()
    return RetrievedDoc(**dict(article)).model_copy(update={"verification_status": "verified_official", "verification_source": "fixture:BLHS2015_D11"})


@pytest.mark.parametrize("answer", [
    WRONG,
    "Nếu thợ sửa thấy trước nguy cơ cháy mà tin cầu dao sẽ bảo vệ, thì đây là lỗi vô ý vì cẩu thả.",
    "Vô ý vì quá tự tin: An không hề thấy trước hậu quả, dù phải và có thể thấy trước.",
    "### 1. **Lỗi vô ý do cẩu thả:**\n- **Lý trí**: Cô Mai đã nhận thấy trước rằng việc này có thể gây hậu quả nguy hại.\n"
    "### 2. Vô ý vì quá tự tin:\n- Lý trí: Cô Mai đã lường trước hậu quả.",
    "Vô ý vì quá tự tin: Bé không hề lường trước hậu quả nghiêm trọng, mặc dù hoàn toàn có thể thấy trước.",
    "Nếu quản đốc biết rủi ro nhưng tin không có sự cố, đó là vô ý cẩu thả.",
    "Đây là lỗi vô ý do cẩu thả vì người trực đã thấy trước hậu quả.",
    "Vô ý do cẩu thả: An không chỉ thấy trước nguy cơ mà còn muốn hậu quả xảy ra.",
])
def test_confidently_wrong_definitions_and_examples(answer):
    issue = fault_teaching_issue(QUESTION, answer, [], WHEN)
    assert issue and "hai tình huống" in issue


@pytest.mark.parametrize("answer", [
    NEGLIGENCE + "\n" + OVERCONFIDENCE,
    NEGLIGENCE[:-1] + ", còn " + OVERCONFIDENCE,
    "An đã thấy trước hậu quả nên tình huống này không phải là lỗi vô ý do cẩu thả.",
    "Không thể gọi việc đã lường trước hậu quả là vô ý do cẩu thả.",
    "Nếu An chưa biết rõ có thấy trước hậu quả hay không, chưa đủ dữ kiện để khẳng định vô ý do cẩu thả.",
    "Không đúng khi nói 'vô ý do cẩu thả là đã thấy trước hậu quả'.",
    "Ai đó cho rằng vô ý do cẩu thả là đã thấy trước hậu quả. Nhận định đó là sai.",
    "> Vô ý do cẩu thả là đã thấy trước hậu quả.\n\n" + NEGLIGENCE,
    "Vô ý do cẩu thả là đã thấy trước hậu quả?\n" + NEGLIGENCE,
    "Thấy trước hậu quả có phải vô ý do cẩu thả?\n" + NEGLIGENCE,
    "Vô ý vì quá tự tin: không mong muốn hậu quả nhưng đã thấy trước nguy cơ và tin rằng hậu quả không xảy ra.",
    "So với vô ý do cẩu thả, người vô ý vì quá tự tin thấy trước hậu quả.",
    "Vô ý do cẩu thả: An không thể xác định chắc chắn nguy cơ có tồn tại hay không.",
    "Vô ý do cẩu thả: người trực không biết nguy cơ nhưng tin đèn tín hiệu đang hoạt động.",
    "Về vô ý do cẩu thả, hãy xét vì sao một người khác đã lường trước hậu quả.",
    "Ví dụ về một cách phân loại sai:\n```text\nVô ý do cẩu thả: An đã thấy trước hậu quả.\n```",
    "Vô ý do cẩu thả là khi không thấy trước hậu quả. Người khác trong cùng nhóm đã lường trước nguy cơ.",
    "#### Lỗi vô ý do cẩu thả:\n- Lý trí: Không thấy trước hậu quả dù phải và có thể thấy trước.\n"
    "- Ví dụ: Người trực không lường trước sự cố dù phải xem cảnh báo.",
    "Họ không thấy trước hậu quả (vô ý do cẩu thả), mặc dù phải và có thể thấy trước.",
])
def test_preserves_negated_ambiguous_or_contrasting_explanations(answer):
    assert fault_teaching_issue(QUESTION, answer, [], WHEN) is None


def test_outside_teaching_scope():
    question = "Cửa hàng cần lưu danh sách kiểm tra thiết bị như thế nào?"
    assert fault_teaching_issue(question, WRONG, [], WHEN) is None


@pytest.mark.parametrize("prefix", ["Khoản 1 Điều 11 BLHS 2015", "Điều 11 Bộ luật Hình sự năm 2015"])
def test_scopes_explicit_attribution_to_verified_article(article, prefix):
    question = "Giải thích các loại lỗi theo Điều 11 BLHS 2015."
    answer = prefix + ", " + WRONG
    assert "Điều 11" in fault_teaching_issue(question, answer, [article], WHEN)
    assert fault_teaching_issue(question, answer, [], WHEN) is None
    assert fault_teaching_issue(QUESTION, "Điều 11. " + WRONG, [], WHEN) is None
    assert fault_teaching_issue(QUESTION, "Điều 11 BLHS 1999. " + WRONG, [article], WHEN) is None
    assert fault_teaching_issue(question, answer, [article], date(2017, 12, 31)) is None
    for invalid in [
        article.model_copy(update={"is_active": False}),
        article.model_copy(update={"verification_source": None}),
        article.model_copy(update={"content": article.content.split("\n2.")[0] + " […]"}),
        article.model_copy(update={"law_code": "BLDS2015"}),
    ]:
        assert fault_teaching_issue(question, answer, [invalid], WHEN) is None
    assert fault_teaching_issue(question, answer, [article, article.model_copy(
        update={"content": article.content + "\n3. Nội dung mâu thuẫn."}
    )], WHEN) is None


def test_rejects_swapped_explicit_clauses_even_when_described_consequences_match(article):
    question = "So sánh hai khoản của Điều 11 BLHS 2015."
    answer = "Theo khoản 2 Điều 11 BLHS 2015, " + OVERCONFIDENCE
    assert "khoản 1" in fault_teaching_issue(question, answer, [article], WHEN)
    answer = "Theo khoản 1 Điều 11 BLHS 2015, " + NEGLIGENCE
    assert "khoản 2" in fault_teaching_issue(question, answer, [article], WHEN)
    assert fault_teaching_issue(question, "Theo khoản 2 Điều 11 BLHS 2015, " + NEGLIGENCE, [article], WHEN) is None
    assert fault_teaching_issue(
        question, "Điều 11 BLHS 2015, khoản 1 và khoản 2 lần lượt quy định " +
        OVERCONFIDENCE[:-1] + " và " + NEGLIGENCE, [article], WHEN,
    ) is None

@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    return build_pinned_corpus(tmp_path_factory.mktemp("fault-chat") / "corpus.db")


@pytest.mark.parametrize("stream", [True, False])
def test_teaching_contradiction_is_repaired_and_only_repair_is_visible(corpus, tmp_path, stream):
    right = NEGLIGENCE + "\n" + OVERCONFIDENCE
    visible, stored, calls = exchange(
        corpus, tmp_path / "session.db", query=QUESTION, mode="FREE_CHAT", stream=stream,
        replies=(WRONG, right),
    )
    assert calls == 2
    assert visible["telemetry"]["answer_source"] == "llm_repaired"
    assert visible["telemetry"]["self_repair_succeeded"]
    assert visible["answer"] == stored["content"] == right


def test_repeated_contradiction_cannot_reach_history(corpus, tmp_path):
    visible, stored, calls = exchange(
        corpus, tmp_path / "session.db", query=QUESTION, mode="FREE_CHAT", replies=(WRONG,),
    )
    assert calls == 2
    assert visible["telemetry"]["answer_source"] not in ("llm", "llm_repaired")
    assert WRONG not in visible["answer"]
    assert WRONG not in stored["content"]

def test_runtime_pin_includes_the_new_verifier_and_preserves_historical_stage():
    from research.v3.unified import dev_collect as collect

    names = ("app", "model_review", "v3_chat", "quotation_check", "prompts", "evidence_packing")
    manifest = {"corpora": {}, "files": {name + ".py": {"sha256": "0" * 64} for name in names}}
    session = collect.Session.offline("C2", 3407)
    historical = collect.runtime("C2", manifest, session)
    subset = {name + ".py": "0" * 64 for name in names[:4]}
    assert historical["postcheck_sha256"] == collect.pin(subset)

    manifest["files"]["fault_review.py"] = {"sha256": "1" * 64}
    candidate = collect.runtime("C2", manifest, session)
    assert candidate["postcheck_sha256"] == collect.pin({**subset, "fault_review.py": "1" * 64})
    assert candidate["prompt_sha256"] == historical["prompt_sha256"]

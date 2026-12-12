"""Regression coverage for the amended road traffic offence and special notice rule."""
from engine.tests.test_cloud_v2_vppl_sources import store
from engine.tests.test_cloud_v2_qppl_final_audit import exchange


def test_road_traffic_clause_three_is_retrievable_and_does_not_enlarge_age_list(store, tmp_path):
    article, = store.exact_article_lookup("BLHS2015", 260)
    assert article.verification_status == "verified_official"
    assert article.effective_date == "2018-01-01"
    assert "12/2017/QH14" in article.verification_source
    clauses = {d.clause_id: d.content for d in store.get_clauses_for_article(article.doc_id)}
    assert "07 năm đến 15 năm" in clauses["BLHS2015_D260_K3"]
    assert "1.500.000.000" in clauses["BLHS2015_D260_K3_Pc"]
    query = (
        "Năm 2024, N được 15 tuổi 3 tháng khi thực hiện hành vi. Đề cho hành vi thuộc khoản 3 "
        "Điều 260 BLHS 2015 đã sửa đổi năm 2017, mức cao nhất là 15 năm tù. "
        "Phân loại theo Điều 9 và xác định N có thuộc độ tuổi chịu trách nhiệm hình sự theo Điều 12 không."
    )
    visible, _, calls = exchange(store.db_path, tmp_path / "s.db", mode="AUTO", query=query, stream=True)
    assert not calls and visible["telemetry"]["answer_source"] == "symbolic"
    answer = visible["answer"].casefold()
    assert "rất nghiêm trọng" in answer and "không" in answer
    assert "BLHS2015_D260" in visible["telemetry"]["final_provenance"]["verified_parts"]["source_ids"]


def test_employee_notice_special_rule_and_exceptions_are_not_lost(store):
    article, = store.exact_article_lookup("BLLD2019", 35)
    assert article.verification_status == "verified_official" and article.effective_date == "2021-01-01"
    assert "45/2019/QH14" in article.verification_source
    clauses = {d.clause_id: d.content for d in store.get_clauses_for_article(article.doc_id)}
    assert "công việc đặc thù" in clauses["BLLD2019_D35_K1_Pd"]
    assert "không cần báo trước" in clauses["BLLD2019_D35_K2"]
    assert "không trung thực" in clauses["BLLD2019_D35_K2_Pg"]

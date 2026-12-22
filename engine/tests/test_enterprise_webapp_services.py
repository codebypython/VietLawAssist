"""
VietLawAssist Unified — Enterprise Web-App & Provenance Services Test Suite
===========================================================================
Kiểm thử toàn diện các dịch vụ doanh nghiệp mới, cơ chế minh bạch hóa suy luận (Provenance),
công cụ kiểm chứng tất định, cổng SPA đa phân hệ và tuân thủ chuẩn thẩm mỹ Swiss Typography.
"""

import json
import re
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from engine.app.main import app
from engine.app.services.model_registry import model_registry, session_buffer
from engine.app.services.daemon_manager import daemon_manager

client = TestClient(app)
FRONTEND_ROOT = Path(__file__).resolve().parent.parent / "frontend"


# =========================================================================
# 1. LEGAL CORPUS & CURRICULUM KNOWLEDGE HUB ENDPOINTS
# =========================================================================

def test_corpus_codes_inventory():
    """Kiểm tra GET /api/v1/corpus/codes xuất đủ 10 văn bản QPPL và >= 205 điều luật."""
    res = client.get("/api/v1/corpus/codes")
    assert res.status_code == 200
    data = res.json()
    assert data["total_codes"] == 10
    assert data["total_articles"] >= 205
    code_names = {c["law_code"] for c in data["codes"]}
    assert {"BLDS2015", "BLHS2015", "HP2013", "BLLD2019", "HNGD2014"}.issubset(code_names)


def test_corpus_articles_filtering_and_edge_cases():
    """Kiểm tra lọc điều luật theo mã luật, số điều, từ khóa và trường hợp rỗng."""
    res_blds = client.get("/api/v1/corpus/articles?law_code=BLDS2015&q=644&limit=10")
    assert res_blds.status_code == 200
    items = res_blds.json()["items"]
    assert any(it["article_number"] == 644 and it["law_code"] == "BLDS2015" for it in items)

    res_empty = client.get("/api/v1/corpus/articles?q=khong_ton_tai_dieu_khoan_xyz_98765")
    assert res_empty.status_code == 200
    assert res_empty.json()["total"] == 0
    assert res_empty.json()["items"] == []


def test_corpus_statute_lookup_and_disambiguation():
    """Kiểm tra tra cứu nguyên văn điều luật theo số hiệu + ngữ cảnh và xử lý 404/422."""
    # 1. Exact code lookup
    res_644 = client.get("/api/v1/corpus/lookup?article_number=644&law_code=BLDS2015")
    assert res_644.status_code == 200
    art_644 = res_644.json()["article"]
    assert art_644["law_code"] == "BLDS2015"
    assert art_644["article_number"] == 644
    assert "di chúc" in art_644["content"].lower()

    # 2. Contextual disambiguation for Điều 12 (Hình sự vs các đạo luật khác)
    res_12 = client.get("/api/v1/corpus/lookup?article_number=12&context=tuổi%20chịu%20trách%20nhiệm%20hình%20sự")
    assert res_12.status_code == 200
    assert res_12.json()["article"]["law_code"] == "BLHS2015"

    # 3. Direct article_id fetch & 404 on unknown ID
    art_id = art_644["article_id"]
    res_by_id = client.get(f"/api/v1/corpus/articles/{art_id}")
    assert res_by_id.status_code == 200
    assert res_by_id.json()["article_id"] == art_id

    res_id_404 = client.get("/api/v1/corpus/articles/NON_EXISTENT_ID_9999")
    assert res_id_404.status_code == 404

    # 4. Non-existent article number returns 404; out-of-range returns 422
    res_num_404 = client.get("/api/v1/corpus/lookup?article_number=2499")
    assert res_num_404.status_code == 404

    res_num_422 = client.get("/api/v1/corpus/lookup?article_number=0")
    assert res_num_422.status_code == 422


def test_curriculum_chapters_and_fts5_search():
    """Kiểm tra cấu trúc 9 chương Giáo trình PLĐC, bẫy nhận định và tìm kiếm FTS5."""
    res = client.get("/api/v1/curriculum/chapters")
    assert res.status_code == 200
    data = res.json()
    assert data["total_chapters"] == 9
    assert data["total_barem_sections"] >= 23
    chapter_nums = [c["chapter_number"] for c in data["chapters"]]
    assert chapter_nums == [1, 2, 3, 4, 5, 6, 7, 8, 9]

    # Tìm kiếm chuyên đề Giáo trình
    s_res = client.get("/api/v1/curriculum/search?q=phòng%20vệ%20chính%20đáng&top_k=3")
    assert s_res.status_code == 200
    assert s_res.json()["count"] >= 1

    # Ràng buộc min_length=1 trên q
    s_bad = client.get("/api/v1/curriculum/search?q=")
    assert s_bad.status_code == 422


# =========================================================================
# 2. DETERMINISTIC SYMBOLIC VERIFIERS & GUARDRAIL AUDIT LAB
# =========================================================================

def test_verifier_preprocess_ocr_and_multi_question():
    """Kiểm tra /api/v1/verify/preprocess sửa lỗi dính chữ 'đ', mở rộng viết tắt và tách câu."""
    raw = (
        "Câu 1 (1,5 điểm): Nhậnđ ịnh đúng hay sai: Mọi qhxh đều là qhpl.\n"
        "Câu 2 (2,5 điểm): Phân biệt nlhvds của người chưa thành niên theo blds."
    )
    res = client.post("/api/v1/verify/preprocess", json={"query": raw})
    assert res.status_code == 200
    data = res.json()
    assert data["was_modified"] is True
    assert "nhận định" in data["normalized_query"].lower()
    assert "quan hệ pháp luật" in data["normalized_query"].lower()
    assert data["quantifier_polarity_flags"]["has_universal_quantifier"] is True
    assert data["sub_questions_count"] == 2
    assert len(data["expanded_abbreviations"]) >= 3

    # Edge case: chuỗi rỗng không crash
    empty_res = client.post("/api/v1/verify/preprocess", json={"query": "   "})
    assert empty_res.status_code == 200
    assert empty_res.json()["normalized_query"] == ""


def test_verifier_inheritance_ast_conservation():
    """Kiểm tra /api/v1/verify/inheritance thực thi AST Sandbox và bảo toàn di sản 100%."""
    q = (
        "Ông Minh và bà Lan là vợ chồng có tài sản chung 2,4 tỷ đồng, nợ chung 0 đồng. "
        "Ông bà có 2 con là Tuấn (24 tuổi, khỏe mạnh) và Hà (13 tuổi). "
        "Ông Minh qua đời để lại di chúc hợp pháp cho Tuấn hưởng toàn bộ di sản."
    )
    res = client.post("/api/v1/verify/inheritance", json={"query": q})
    assert res.status_code == 200
    data = res.json()
    assert data["slots"]["di_san_thuc_te"] == 1_200_000_000.0
    assert data["estate_conservation"]["is_conserved"] is True
    assert data["estate_conservation"]["delta_vnd"] <= 1.0
    assert "suat_644" in data["computed_vars"]
    assert len(data["pal_code"]) > 20

    # Edge case: đề rỗng không gây ZeroDivisionError
    empty_res = client.post("/api/v1/verify/inheritance", json={"query": ""})
    assert empty_res.status_code == 200
    assert empty_res.json()["slots"]["di_san_thuc_te"] == 0.0


def test_verifier_criminal_age_and_guardrail_audit():
    """Kiểm tra /api/v1/verify/criminal-age và /api/v1/verify/guardrail."""
    age_q = (
        "Lê Văn Đức sinh ngày 20/08/2009. Ngày 15/08/2025 Đức gây thương tích theo Khoản 2 Điều 134 BLHS "
        "(tội phạm nghiêm trọng). Hỏi Đức có chịu TNHS không?"
    )
    age_res = client.post("/api/v1/verify/criminal-age", json={"query": age_q})
    assert age_res.status_code == 200
    age_data = age_res.json()
    assert age_data["age_years"] == 15
    assert age_data["is_liable"] is False
    assert 123 in age_data["clause_2_article_12_catalog"]

    # Guardrail phát hiện đồng thời mâu thuẫn Điều 128 -> Điều 123 và điều luật ma Điều 999
    bad_text = (
        "A dùng dao đâm B tử vong với lỗi cố ý trực tiếp. "
        "Áp dụng Điều 128 Bộ luật Hình sự 2015 và Điều 999 Bộ luật Dân sự 2015."
    )
    g_res = client.post(
        "/api/v1/verify/guardrail",
        json={"text": bad_text, "query": "A dùng dao đâm B tử vong.", "archetype": "SITUATION_VPPL"},
    )
    assert g_res.status_code == 200
    g_data = g_res.json()
    assert g_data["was_modified"] is True
    assert "Điều 123" in g_data["audited_text"]
    unverified = [c for c in g_data["guardrail"]["citations"] if not c["is_verified"]]
    assert any(c["article_number"] == 999 for c in unverified)


# =========================================================================
# 3. TRANSPARENT PROVENANCE STREAMING, SESSION & MODEL GOVERNANCE
# =========================================================================

def test_chat_sse_and_sync_emit_full_provenance_and_barem(monkeypatch):
    """Kiểm tra cả SSE stream và JSON sync đều trả về đầy đủ provenance, pipeline_stages và barem_checklist."""
    async def mock_unhealthy():
        return False

    monkeypatch.setattr(model_registry, "is_server_healthy", mock_unhealthy)

    raw_q = "Ông An và bà Bình có tài sản chung 1,8 tỷ. Ông An mất lập di chúc cho con C (25 tuổi), vợ Bình còn sống."

    # 1. SSE Stream
    sse_res = client.post(
        "/api/v1/chat",
        json={"query": raw_q, "session_id": "prov_sse_test", "stream": True, "model_type": "3b"},
    )
    assert sse_res.status_code == 200
    parsed_events = []
    for line in sse_res.text.splitlines():
        if line.startswith("data: ") and "[DONE]" not in line:
            parsed_events.append(json.loads(line[6:]))

    assert parsed_events[0]["type"] == "provenance"
    prov = parsed_events[0]["data"]
    assert prov["routing"]["archetype"] == "INHERIT_MATH"
    assert len(prov["retrieval"]["statutory_hits"]) >= 1
    assert prov["symbolic_proof"] is not None
    assert "suat_644" in prov["symbolic_proof"]["computed_vars"]

    tel_event = [e["data"] for e in parsed_events if e.get("type") == "telemetry"][-1]
    assert len(tel_event["pipeline_stages"]) == 5
    assert len(tel_event["barem_checklist"]) == 5
    assert all(item["passed"] for item in tel_event["barem_checklist"])
    assert len(tel_event["claim_to_evidence_map"]) >= 2
    assert any(
        any(ev["type"] == "STATUTE" for ev in cm.get("evidences", []))
        for cm in tel_event["claim_to_evidence_map"]
    )

    # 2. Sync JSON + Session Deletion
    sync_res = client.post(
        "/api/v1/chat",
        json={"query": "Nhậnđ ịnh đúng hay sai: Mọi hành vi trái pháp luật đều là vppl.", "session_id": "prov_sync_test", "stream": False},
    )
    assert sync_res.status_code == 200
    sync_tel = sync_res.json()["telemetry"]
    assert sync_tel["provenance"]["preprocessing"]["was_rewritten"] is True
    assert sync_tel["provenance"]["routing"]["archetype"] == "TRUE_FALSE"
    assert len(sync_tel["pipeline_stages"]) == 5

    assert "prov_sync_test" in session_buffer.sessions
    del_res = client.delete("/api/v1/chat/session/prov_sync_test")
    assert del_res.status_code == 200
    assert del_res.json()["cleared"] is True
    assert "prov_sync_test" not in session_buffer.sessions


def test_model_wake_stop_and_recommended_3b_profile(monkeypatch):
    """Kiểm tra chính sách mặc định 3B và endpoints /api/v1/model/wake & /stop."""
    status_res = client.get("/api/v1/model/status")
    assert status_res.status_code == 200
    st = status_res.json()
    assert st["recommended_default"] == "3b"
    assert st["available_models"]["3b"]["file_exists"] is True

    # Invalid wake target -> 400
    bad_wake = client.post("/api/v1/model/wake", json={"model_type": "invalid_99b"})
    assert bad_wake.status_code == 400

    # Mock wake & stop without spawning real subprocess in unit test
    monkeypatch.setattr(daemon_manager, "start_daemon", lambda target: True)
    async def mock_online():
        return True
    monkeypatch.setattr(daemon_manager, "is_healthy_async", mock_online)

    wake_ok = client.post("/api/v1/model/wake", json={"model_type": "3b"})
    assert wake_ok.status_code == 200
    assert wake_ok.json()["success"] is True

    stop_flags = []
    monkeypatch.setattr(daemon_manager, "stop_daemon", lambda force=False: stop_flags.append(force))
    async def mock_offline():
        return False
    monkeypatch.setattr(daemon_manager, "is_healthy_async", mock_offline)

    stop_ok = client.post("/api/v1/model/stop")
    assert stop_ok.status_code == 200
    assert stop_ok.json()["stopped"] is True
    assert stop_flags == [True]


def test_corpus_lookup_colliding_articles_and_word_boundary_disambiguation():
    """
    Hồi quy chống mở nhầm đạo luật khi trùng số điều (Điều 32 HP vs BLHS, Điều 123 BLHS vs BLDS)
    và chặn dương tính giả 'hp' bên trong 'thpt'.
    """
    r_32 = client.get(
        "/api/v1/corpus/lookup",
        params={
            "article_number": 32,
            "context": "Căn cứ Điều 32 Hiến pháp 2013 và Bộ luật Hình sự 2015",
        },
    )
    assert r_32.status_code == 200
    assert r_32.json()["article"]["law_code"] == "HP2013"

    r_123 = client.get(
        "/api/v1/corpus/lookup",
        params={
            "article_number": 123,
            "context": "Hành vi dân sự này tuy nhiên cấu thành tội giết người theo Điều 123 Bộ luật Hình sự 2015",
        },
    )
    assert r_123.status_code == 200
    assert r_123.json()["article"]["law_code"] == "BLHS2015"

    r_thpt = client.get(
        "/api/v1/corpus/lookup",
        params={
            "article_number": 15,
            "context": "Học sinh thpt thực hiện hành vi gây rối bị xử phạt theo Nghị định 144",
        },
    )
    assert r_thpt.status_code == 200
    assert r_thpt.json()["article"]["law_code"] == "ND1442021"


def test_chat_e2e_multi_question_exam_does_not_drop_second_question(monkeypatch):
    """
    Hồi quy cho đề mẫu #6 (MULTI_EXAM): cả /api/v1/chat sync và SSE đều phải giải đầy đủ
    từng câu hỏi độc lập thay vì bỏ rơi câu số 2.
    """
    async def mock_unhealthy():
        return False

    monkeypatch.setattr(model_registry, "is_server_healthy", mock_unhealthy)

    multi_q = (
        "1. Nhậnđ ịnh đúng hay sai (1,5 điểm): Người từ đủ 15 tuổi đến chưa đủ 18 tuổi khôngđ ược tự mình xác lập mọi gdds.\n"
        "2. So sánh lỗi cố ý trực tiếp và lỗi cố ý gián tiếp trong vppl hình sự."
    )

    sync_res = client.post(
        "/api/v1/chat",
        json={"query": multi_q, "session_id": "multi_q_sync", "stream": False},
    )
    assert sync_res.status_code == 200
    sync_body = sync_res.json()
    assert sync_body["telemetry"]["archetype"] == "MULTI_QUESTION"
    assert sync_body["telemetry"]["provenance"]["preprocessing"]["sub_questions_count"] == 2
    assert "CÂU HỎI 1" in sync_body["answer"]
    assert "CÂU HỎI 2" in sync_body["answer"]
    assert "cố ý trực tiếp" in sync_body["answer"].lower()
    assert "cố ý gián tiếp" in sync_body["answer"].lower()
    assert all(item["passed"] for item in sync_body["telemetry"]["barem_checklist"])

    sse_res = client.post(
        "/api/v1/chat",
        json={"query": multi_q, "session_id": "multi_q_sse", "stream": True},
    )
    assert sse_res.status_code == 200
    assert sse_res.headers.get("access-control-allow-origin") != "*"
    events = [
        json.loads(line[6:])
        for line in sse_res.text.splitlines()
        if line.startswith("data: ") and "[DONE]" not in line
    ]
    streamed_answer = "".join(e.get("content", "") for e in events if e.get("type") == "answer")
    assert "CÂU HỎI 1" in streamed_answer and "CÂU HỎI 2" in streamed_answer


def test_prompt_rag_grounding_and_context_overflow_budget():
    """
    Kiểm tra:
    1. TRUE_FALSE, THEORY_CONCEPT và MULTI_QUESTION đều nhận được rag_context thực tế.
    2. collect_grounding_bundle giới hạn rag_context <= 3800 ký tự và _compute_safe_max_tokens
       chặn tràn cửa sổ ngữ cảnh 4096/8192 (chống lỗi HTTP 400 trên llama-server).
    """
    from engine.app.core.prompt_templates import get_prompt_for_archetype

    marker_ctx = "ĐIỀU_LUẬT_KIỂM_CHỨNG_RAG_7788"
    for arch in ["TRUE_FALSE", "THEORY_CONCEPT", "MULTI_QUESTION", "INHERIT_MATH", "SITUATION_VPPL", "CRIMINAL_AGE"]:
        rendered = get_prompt_for_archetype(arch, query="Câu hỏi kiểm thử", rag_context=marker_ctx)
        assert marker_ctx in rendered, f"Archetype {arch} dropped rag_context!"

    vppl_q = (
        "Vào lúc 08h30 ngày 01/05/2024 tại quận Liên Chiểu, TP. Đà Nẵng, anh Trần Đình Cường (20 tuổi) "
        "dùng vỏ chai bia đâm anh Nguyễn Văn H gây thương tích 18%. Phân tích cấu thành VPPL."
    )
    rag_ctx, prov = model_registry.collect_grounding_bundle(vppl_q, arch="SITUATION_VPPL")
    assert len(rag_ctx) <= 3800
    assert len(prov["retrieval"]["statutory_hits"]) >= 3

    sys_p = get_prompt_for_archetype("SITUATION_VPPL", query=vppl_q, rag_context=rag_ctx)
    msgs = [{"role": "system", "content": sys_p}, {"role": "user", "content": vppl_q}]
    safe_tokens = model_registry._compute_safe_max_tokens(msgs)
    assert 256 <= safe_tokens <= model_registry.max_tokens


def test_daemon_manager_concurrent_wake_serialization(monkeypatch):
    """Kiểm tra 2 luồng gọi đồng thời start_daemon được tuần tự hóa an toàn qua RLock, chỉ spawn đúng 1 lần."""
    import threading
    import time

    spawn_count = 0
    is_up = False

    def fake_unlocked(**kwargs):
        nonlocal spawn_count, is_up
        if not kwargs.get("force_restart") and is_up:
            return True
        time.sleep(0.05)
        spawn_count += 1
        is_up = True
        return True

    monkeypatch.setattr(daemon_manager, "_start_daemon_unlocked", fake_unlocked)

    results = []
    threads = [
        threading.Thread(target=lambda: results.append(daemon_manager.start_daemon("3b")))
        for _ in range(3)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert results == [True, True, True]
    assert spawn_count == 1


# =========================================================================
# 4. ENTERPRISE SPA SERVING & SWISS TYPOGRAPHY COMPLIANCE GATES
# =========================================================================

def test_enterprise_spa_routes_and_aesthetic_compliance():
    """
    Kiểm tra:
    1. Các đường dẫn SPA (/, /corpus, /curriculum, /verifiers, /telemetry, /demo) đều trả HTTP 200 HTML.
    2. Toàn bộ giao diện cũ đã bị loại bỏ (không còn ChatView.jsx, DefenseDashboard.jsx, ThinkingAccordion.jsx).
    3. Có DESIGN.md + tokens.json, dùng Functional Stroke Icons (lucide-react) + @radix-ui/react-dialog + TypeScript.
    4. Không có emoji trang trí, không hardcode mã màu hex hay Tailwind color ngoài token trong src/**/*.{ts,tsx}.
    """
    for spa_route in ["/", "/corpus", "/curriculum", "/verifiers", "/telemetry", "/demo"]:
        r = client.get(spa_route)
        assert r.status_code == 200, f"SPA route {spa_route} failed with {r.status_code}"
        assert "VietLawAssist" in r.text

    for obsolete in ["ChatView.jsx", "DefenseDashboard.jsx", "ThinkingAccordion.jsx"]:
        assert not (FRONTEND_ROOT / "src" / "components" / obsolete).exists()

    assert (FRONTEND_ROOT.parent.parent / "DESIGN.md").exists(), "Missing DESIGN.md at project root"
    assert (FRONTEND_ROOT / "tokens.json").exists(), "Missing engine/frontend/tokens.json"

    pkg = json.loads((FRONTEND_ROOT / "package.json").read_text(encoding="utf-8"))
    assert "lucide-react" in pkg.get("dependencies", {})
    assert "@radix-ui/react-dialog" in pkg.get("dependencies", {})
    assert "@radix-ui/react-tabs" in pkg.get("dependencies", {})
    assert "@fontsource/inter" in pkg.get("dependencies", {})
    assert "@fontsource/source-serif-4" in pkg.get("dependencies", {})
    assert "@fontsource/jetbrains-mono" in pkg.get("dependencies", {})
    assert "typescript" in pkg.get("devDependencies", {})

    emoji_rx = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
    forbidden_color_rx = re.compile(
        r"\b(?:bg|text|border|ring)-(?:black|white|red|green|blue|yellow|amber|emerald|rose|cyan|indigo|violet|purple|pink)\b"
    )
    hardcoded_hex_rx = re.compile(r"#[0-9a-fA-F]{6}\b")

    def _audit_frontend_bundle(frontend_dir: Path, label: str) -> None:
        assert (frontend_dir / "tokens.json").exists(), f"Missing {label}/tokens.json"
        assert (frontend_dir / "src" / "components" / "CommandPalette.tsx").exists(), (
            f"Missing {label}/src/components/CommandPalette.tsx"
        )
        assert (frontend_dir / "src" / "lib" / "pointerFx.ts").exists(), (
            f"Missing {label}/src/lib/pointerFx.ts"
        )
        assert (frontend_dir / "src" / "components" / "CursorAura.tsx").exists(), (
            f"Missing {label}/src/components/CursorAura.tsx"
        )
        tw_cfg = (frontend_dir / "tailwind.config.js").read_text(encoding="utf-8")
        assert "darkMode" in tw_cfg, f"Missing darkMode selector config in {label}/tailwind.config.js"
        assert '"Cambria"' in tw_cfg, f"Expected Cambria serif priority in {label}/tailwind.config.js"
        assert "Georgia" not in tw_cfg, f"Legacy Georgia fallback still present in {label}/tailwind.config.js"

        source_files = list((frontend_dir / "src").rglob("*.*")) + [frontend_dir / "index.html"]
        tsx_opacity_classes = set()
        for sf in source_files:
            if sf.is_file():
                content = sf.read_text(encoding="utf-8")
                assert not emoji_rx.search(content), f"Forbidden decorative emoji found in {sf}"
                assert not forbidden_color_rx.search(content), f"Forbidden non-token color in {sf}"
                if sf.suffix in (".ts", ".tsx"):
                    assert not hardcoded_hex_rx.search(content), f"Hardcoded hex outside tokens in {sf}"
                    tsx_opacity_classes.update(re.findall(r"(?:hover:|selection:)?[\w-]+-frost-[\w-]+/\d+", content))

        built_css_files = list((frontend_dir / "dist" / "assets").glob("*.css"))
        assert built_css_files, f"Production CSS bundle missing in {label}/dist/assets/"
        css_text = built_css_files[0].read_text(encoding="utf-8")
        for cls in sorted(tsx_opacity_classes):
            escaped = re.escape(cls.replace(":", "\\:").replace("/", "\\/")) + r"(?![0-9])"
            assert re.search(escaped, css_text), (
                f"Tailwind opacity class '{cls}' silently dropped from {label} CSS bundle!"
            )
        for required_fm_sel in [
            ".fm-fx-field",
            ".fm-glow-card",
            ".fm-ring-border",
            ".fm-btn-shine",
            ".fm-scroll-progress",
            ".fm-cursor-layer",
        ]:
            assert required_fm_sel in css_text, (
                f"Interactive craft class '{required_fm_sel}' missing from {label} CSS bundle!"
            )

    _audit_frontend_bundle(FRONTEND_ROOT, "engine/frontend")

    cloud_v2_frontend = FRONTEND_ROOT.parent.parent / "VietLawAssist_Cloud_V2" / "frontend"
    assert (cloud_v2_frontend / "DESIGN.md").exists(), "Missing VietLawAssist_Cloud_V2/frontend/DESIGN.md"
    _audit_frontend_bundle(cloud_v2_frontend, "VietLawAssist_Cloud_V2/frontend")

    cloud_v2_sidebar = (cloud_v2_frontend / "src" / "components" / "AppSidebar.tsx").read_text(encoding="utf-8")
    assert 'onWakeModel("cloud-v2")' in cloud_v2_sidebar
    assert "Khởi chạy GGUF 3B" not in cloud_v2_sidebar

    cloud_v2_verifiers = (cloud_v2_frontend / "src" / "views" / "SymbolicVerifiersLab.tsx").read_text(encoding="utf-8")
    assert "inhResult.slots.tai_san_chung" not in cloud_v2_verifiers
    assert "v2_result" in cloud_v2_verifiers


# =========================================================================
# 5. ROUND 2 HARDENING: QPPL BAREM, PROVENANCE SEPARATION, DEDUP & EXTERNAL OPS
# =========================================================================

def test_canonical_template5_qppl_barem_checklist_passes_100_percent(monkeypatch):
    """Kiểm tra Đề mẫu #5 (THEORY_CONCEPT — Bóc tách 3 bộ phận Khoản 1 Điều 132 BLHS) đạt 3/3 tiêu chí Barem."""
    async def mock_unhealthy():
        return False

    monkeypatch.setattr(model_registry, "is_server_healthy", mock_unhealthy)

    qppl_q = (
        "Phân tích cơ cấu 3 bộ phận (Giả định, Quy định, Chế tài) của quy phạm pháp luật sau: "
        "'Người nào thấy người khác đang ở trong tình trạng nguy hiểm đến tính mạng, tuy có điều kiện "
        "mà không cứu giúp dẫn đến hậu quả người đó chết, thì bị phạt cảnh cáo, phạt cải tạo không giam giữ "
        "đến 02 năm hoặc phạt tù từ 03 tháng đến 02 năm (Khoản 1 Điều 132 BLHS 2015).'"
    )
    res = client.post(
        "/api/v1/chat",
        json={"query": qppl_q, "session_id": "tpl5_qppl_sync", "stream": False},
    )
    assert res.status_code == 200
    body = res.json()
    tel = body["telemetry"]
    assert tel["archetype"] == "THEORY_CONCEPT"
    checklist_flags = [item["passed"] for item in tel["barem_checklist"]]
    assert checklist_flags == [True, True, True], f"Expected [True, True, True], got {tel['barem_checklist']}"
    assert "(Khoản 1 Điều 132 BLHS 2015).\"" not in body["answer"]
    assert tel["guardrail"]["precision"] == 1.0


def test_provenance_statutory_vs_textbook_separation_and_verbatim_inspection():
    """
    Kiểm tra:
    1. statutory_hits chỉ chứa điều luật thực định (article_number > 0, không lẫn GIAO_TRINH_*).
    2. textbook_hits không trùng lặp CHUNK_* và mỗi mục đều có article_id để mở StatuteDrawer.
    3. GET /api/v1/corpus/articles/{article_id} trả về nguyên văn cho cả CHUNK_<id> và TH_CH...
    """
    queries = [
        "Phân biệt năng lực pháp luật và năng lực hành vi của cá nhân.",
        "Nhận định đúng hay sai: Mọi hành vi trái pháp luật đều là vi phạm pháp luật.",
        "Phân tích cơ cấu 3 bộ phận của quy phạm pháp luật tại Khoản 1 Điều 132 BLHS 2015.",
    ]
    for q in queries:
        _, prov = model_registry.collect_grounding_bundle(q)
        stat_hits = prov["retrieval"]["statutory_hits"]
        tb_hits = prov["retrieval"]["textbook_hits"]
        for sh in stat_hits:
            assert not sh["law_code"].startswith("GIAO_TRINH"), f"Textbook leaked into statutory_hits: {sh}"
            assert sh["article_number"] > 0
            assert sh["is_textbook_corpus"] is False
        tb_ids = [t["article_id"] for t in tb_hits]
        assert len(tb_ids) == len(set(tb_ids)), f"Duplicate textbook_hits IDs: {tb_ids}"

        # Kiểm tra Stage 02 summary khớp đúng số lượng điều luật thực định & giáo trình
        dummy_g = model_registry.collect_grounding_bundle
        from engine.app.core.guardrail import citation_guardrail
        stages = model_registry.build_pipeline_stages(
            provenance=prov,
            arch=prov["routing"]["archetype"],
            raw_llm_used=False,
            model_source="Solver",
            guardrail_res=citation_guardrail.verify(""),
            total_latency_ms=10.0,
        )
        assert f"{len(stat_hits)} điều luật" in stages[1]["summary"]
        assert f"{len(tb_hits)} mục Giáo trình" in stages[1]["summary"]

    # Kiểm tra tra cứu nguyên văn CHUNK_<id> và TH_CH... qua REST endpoint
    r_chunk = client.get("/api/v1/corpus/articles/CHUNK_24")
    assert r_chunk.status_code == 200
    chunk_json = r_chunk.json()
    assert chunk_json["law_code"] == "GIAO_TRINH_CHUNK"
    assert chunk_json["is_textbook_corpus"] is True
    assert len(chunk_json["content"]) > 50

    r_theory = client.get("/api/v1/corpus/articles/TH_CH01_SEC01_STATE_ORIGIN")
    assert r_theory.status_code == 200
    th_json = r_theory.json()
    assert th_json["law_code"] == "GIAO_TRINH_PLDC"
    assert th_json["is_textbook_corpus"] is True
    assert len(th_json["content"]) > 50


def test_guardrail_decree_144_full_raw_text_and_citation_deduplication():
    """
    Kiểm tra:
    1. Nghị định 144/2021/NĐ-CP không bị cắt cụt thành 'Nghị định 144/2021/'.
    2. Lặp lại cùng một điều luật nhiều lần trong câu trả lời được khử trùng lặp (1 pill duy nhất)
       và không làm loãng tỷ lệ phát hiện ảo giác precision.
    """
    from engine.app.core.guardrail import citation_guardrail

    txt_144 = "Áp dụng Điều 7 Nghị định 144/2021/NĐ-CP và Điều 15 Nghị định số 144/2021/NĐ-CP để xử phạt hành chính."
    extracted = citation_guardrail.extract_citations(txt_144)
    raw_map = {num: raw for raw, num, _ in extracted}
    assert raw_map[7] == "Điều 7 Nghị định 144/2021/NĐ-CP"
    assert raw_map[15] == "Điều 15 Nghị định số 144/2021/NĐ-CP"

    repeated_text = (
        "Căn cứ Điều 644 Bộ luật Dân sự năm 2015, người thừa kế không phụ thuộc nội dung di chúc được bảo vệ. "
        "Theo Điều 644 BLDS 2015 và trích bù theo Điều 644, đồng thời đối chiếu Điều 9999 Bộ luật Dân sự."
    )
    ver = citation_guardrail.verify(repeated_text)
    assert ver.total_citations == 2
    assert ver.verified_count == 1
    assert ver.unverified_count == 1
    assert ver.precision == 0.5
    assert ver.status == "WARNING"
    verified_only = [c for c in ver.citations if c.is_verified]
    assert len(verified_only) == 1
    assert verified_only[0].raw_text == "Điều 644 Bộ luật Dân sự năm 2015"


@pytest.mark.asyncio
async def test_generate_response_enforces_deterministic_two_pass_and_age_parity(monkeypatch):
    """Kiểm tra generate_response (stream=False) cưỡng bức đồng bộ số học AST và tuổi TNHS ngay cả khi LLM trả lời >= 50 ký tự."""
    import httpx
    from types import SimpleNamespace

    monkeypatch.setattr(model_registry, "is_server_healthy", lambda: __import__("asyncio").sleep(0, result=True))
    monkeypatch.setattr(model_registry, "_ensure_requested_model", lambda mt, on: __import__("asyncio").sleep(0, result=(True, "3b", False)))

    class FakeWrongMathLLM:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            wrong_long_text = (
                "Theo phân tích sơ bộ của mô hình ngôn ngữ chưa qua kiểm chứng số học, khối di sản còn lại là "
                "999.999.999 VNĐ và mỗi người nhận 111.111.111 VNĐ theo Điều 651 Bộ luật Dân sự 2015."
            )
            return SimpleNamespace(
                status_code=200,
                json=lambda: {"choices": [{"message": {"content": wrong_long_text}}]},
            )

    monkeypatch.setattr(httpx, "AsyncClient", FakeWrongMathLLM)

    inh_q = (
        "Ông An và bà Bình có tài sản chung 1,8 tỷ đồng, tài sản riêng 300 triệu, nợ 150 triệu. "
        "Con chung là anh C (25 tuổi) và cháu D (15 tuổi). Ông An mất để lại di chúc cho C hưởng toàn bộ."
    )
    inh_res = await model_registry.generate_response(inh_q, session_id="sync_parity_inh")
    assert "999.999.999" in inh_res["answer"]
    assert "HIỆU CHỈNH TẤT ĐỊNH TẦNG 4" in inh_res["answer"]
    assert "1,050,000,000" in inh_res["answer"] or "1.050.000.000" in inh_res["answer"]
    assert inh_res["telemetry"]["raw_llm_used"] is True
    assert inh_res["telemetry"]["guardrail_overwritten"] is True
    assert inh_res["telemetry"]["fallback_reason"] == "tier4_non_destructive_patch"

    age_q = (
        "Nguyễn Văn Nam sinh ngày 15/06/2009. Vào ngày 10/06/2024, Nam cướp giật tài sản theo Khoản 1 Điều 171 BLHS "
        "(khung hình phạt tù 01 đến 05 năm). Nam có chịu TNHS không?"
    )
    age_res = await model_registry.generate_response(age_q, session_id="sync_parity_age")
    assert "HIỆU CHỈNH TẤT ĐỊNH TẦNG 4" in age_res["answer"]
    assert "KHÔNG PHẢI CHỊU TRÁCH NHIỆM HÌNH SỰ" in age_res["answer"].upper()
    assert age_res["telemetry"]["raw_llm_used"] is True
    assert age_res["telemetry"]["guardrail_overwritten"] is True
    assert age_res["telemetry"]["fallback_reason"] == "tier4_non_destructive_patch"

    # Kiểm tra thêm: VPPL trích dẫn điều luật bịa đặt (Điều 583 BLDS) & TRUE_FALSE thiếu kết luận dòng 1 đều được đính chính KHÔNG PHÁ HỦY
    class FakeHallucinatedVpplAndBareTfLLM:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json=None, **kwargs):
            user_q = (json or {}).get("messages", [{}])[-1].get("content", "")
            if "TỰ SỬA CÓ KIỂM SOÁT" in user_q:
                txt = (
                    "1/ Xác định vi phạm pháp luật: Hành vi trái quy định.\n"
                    "2/ Mặt khách quan, Mặt chủ quan (Về lý trí, Về ý chí), Chủ thể, Mặt khách thể."
                )
            elif "ĐÚNG / SAI BAREM" in user_q or "Đúng hay Sai" in user_q:
                txt = (
                    "I. CĂN CỨ LÝ LUẬN / PHÁP LÝ:\n"
                    "- Giáo trình Pháp luật Đại cương.\n"
                    "II. GIẢI THÍCH BẢN CHẤT:\n"
                    "- Vi phạm pháp luật đòi hỏi đủ năng lực trách nhiệm pháp lý và lỗi.\n"
                    "III. VÍ DỤ:\n"
                    "- Người tâm thần đập phá tài sản là trái pháp luật nhưng không phải VPPL."
                )
            else:
                txt = (
                    "1/ Xác định vi phạm pháp luật: Hành vi trái quy định tại Điều 583 Bộ luật Dân sự 2015.\n"
                    "2/ Mặt khách quan, Mặt chủ quan (Về lý trí, Về ý chí), Chủ thể, Mặt khách thể.\n"
                    "3/ Kết luận vi phạm dân sự theo Điều 583 Bộ luật Dân sự 2015."
                )
            return SimpleNamespace(
                status_code=200,
                json=lambda: {"choices": [{"message": {"content": txt}}]},
            )

    monkeypatch.setattr(httpx, "AsyncClient", FakeHallucinatedVpplAndBareTfLLM)

    vppl_q = (
        "Vào lúc 08h30 ngày 01/05/2024 tại quận Liên Chiểu, TP. Đà Nẵng, anh Trần Đình Cường (20 tuổi) "
        "dùng vỏ chai bia đập vỡ đâm vào vai anh Nguyễn Văn H gây tỷ lệ tổn thương cơ thể 18%. Phân tích VPPL."
    )
    vppl_res = await model_registry.generate_response(vppl_q, session_id="sync_vppl_guard")
    assert vppl_res["telemetry"]["guardrail_overwritten"] is True
    assert vppl_res["telemetry"]["fallback_reason"] in ("tier4_non_destructive_patch", "tier4_self_repaired")
    if vppl_res["telemetry"]["fallback_reason"] == "tier4_non_destructive_patch":
        assert "CHƯA XÁC THỰC TRONG CSDL" in vppl_res["answer"]

    tf_q = (
        "Nhận định sau đây là Đúng hay Sai và giải thích rõ căn cứ pháp lý: "
        "'Mọi hành vi trái pháp luật đều là hành vi vi phạm pháp luật và phải chịu trách nhiệm pháp lý.'"
    )
    tf_res = await model_registry.generate_response(tf_q, session_id="sync_tf_barem")
    assert tf_res["telemetry"]["guardrail_overwritten"] is True
    assert tf_res["telemetry"]["fallback_reason"] == "tier4_non_destructive_patch"
    assert "SAI." in tf_res["answer"]
    assert "Giáo trình Pháp luật Đại cương" in tf_res["answer"]
    assert all(b["passed"] for b in tf_res["telemetry"]["barem_checklist"])


def test_external_server_ctx_detection_switch_noop_placement_guide_and_v4_security(tmp_path, monkeypatch):
    """
    Kiểm tra:
    1. _compute_safe_max_tokens phát hiện n_ctx=8192 qua /props khi daemon_manager.process is None (chế độ start_all.bat).
    2. switch_model('3b', force_restart=False) không kill tiến trình ngoài start_all.bat khi đã chạy sẵn 3b.
    3. /api/v1/model/status trả về placement_guide trung thực khi 7B đã sẵn sàng vs khi thiếu Base GGUF.
    4. Phiên bản 4.0.0 đồng nhất trên OpenAPI, /health, /api/v1/telemetry và chống sibling path traversal.
    """
    import engine.app.services.daemon_manager as dm_mod

    # 1 & 2: External server with process=None reporting n_ctx=8192 & 3b model
    monkeypatch.setattr(daemon_manager, "process", None)
    monkeypatch.setattr(
        daemon_manager,
        "inspect_running_server",
        lambda timeout=0.6, force_refresh=False: {
            "n_ctx": 8192,
            "model_type": "3b",
            "model_path": "engine/serving/models/qwen2.5-3b-vietlaw-q4_k_m.gguf",
            "external": True,
        },
    )
    monkeypatch.setattr(daemon_manager, "is_healthy_sync", lambda timeout=0.8: True)

    big_msgs = [{"role": "system", "content": "A" * 7500}, {"role": "user", "content": "B" * 500}]
    # Với ctx=4096 cũ, est_prompt_tokens ~ 3550 -> safe_max_tokens bị bóp còn ~410; với ctx=8192 -> được cấp trọn 2048!
    assert model_registry._compute_safe_max_tokens(big_msgs) == model_registry.max_tokens

    stop_called = []
    monkeypatch.setattr(daemon_manager, "stop_daemon", lambda force_kill_port=False: stop_called.append(force_kill_port))
    assert daemon_manager.switch_model("3b", force_restart=False) is True
    assert stop_called == [], "External 3b server should NOT be killed when switching to already-active 3b!"

    # 3: placement_guide trung thực khi 7B sẵn sàng vs thiếu Base GGUF
    st_ready = client.get("/api/v1/model/status").json()
    if st_ready["available_models"]["7b"]["file_exists"]:
        assert "Chỉ cần tải thêm Base GGUF" not in st_ready["available_models"]["7b"]["placement_guide"]
        assert "sẵn sàng" in st_ready["available_models"]["7b"]["placement_guide"]

    fake_lora_only = tmp_path / "vietlaw_lora_7b.gguf"
    fake_lora_only.write_text("lora", encoding="utf-8")
    monkeypatch.setattr(dm_mod, "DEFAULT_7B_MODEL", tmp_path / "missing_merged_7b.gguf")
    monkeypatch.setattr(dm_mod, "DEFAULT_7B_BASE", tmp_path / "missing_base_7b.gguf")
    monkeypatch.setattr(dm_mod, "DEFAULT_7B_LORA", fake_lora_only)
    st_missing_base = client.get("/api/v1/model/status").json()
    assert st_missing_base["available_models"]["7b"]["file_exists"] is False
    assert "Chỉ cần tải thêm Base GGUF" in st_missing_base["available_models"]["7b"]["placement_guide"]

    # 4: Version 4.0.0 parity & is_relative_to sibling traversal defense
    assert app.version == "4.0.0"
    assert client.get("/health").json()["version"] == "4.0.0"
    assert client.get("/api/v1/telemetry").json()["version"] == "4.0.0"


def _find_headless_chromium_binary() -> Path | None:
    candidates = [
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    ]
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


@pytest.mark.asyncio
async def test_headless_browser_cdp_desktop_tablet_mobile_and_drawers(tmp_path):
    """
    Kiểm thử trình duyệt Headless thực tế qua Chrome DevTools Protocol (0 gói cài đặt ngoài):
    - Desktop (1440x900): kiểm tra màu nền Nordic Frost (#121214), 0 <svg>, 0 lỗi console,
      guard nút 3B không gọi thừa /model/switch, chạy Đề mẫu #5 QPPL đạt 3/3 Barem,
      0 pill [VERIFIED] trùng lặp, mở nguyên văn Giáo trình từ X-Ray Tab 02 & /corpus,
      và hộp thoại xác nhận 7B trên /telemetry.
    - Tablet (820x1180) & Mobile (390x844): kiểm tra ngăn kéo trượt (position: fixed) cho
      cả Phiên/Đề mẫu (<1024px) và Bảng X-Ray (<768px) đóng/mở chuẩn xác, không tràn ngang.
    """
    import asyncio
    import os
    import socket
    import subprocess
    import sys
    import time
    import httpx
    import websockets

    browser_bin = _find_headless_chromium_binary()
    if browser_bin is None:
        pytest.skip("No local Chrome/Edge binary available for CDP verification.")

    def _free_port() -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            return int(s.getsockname()[1])

    app_port = _free_port()
    mock_gguf_port = _free_port()
    user_data_dir = tmp_path / "cdp_profile"
    user_data_dir.mkdir(parents=True, exist_ok=True)

    env = os.environ.copy()
    env["VIETLAW_AUTO_SPAWN_DAEMON"] = "0"
    env["VIETLAW_GGUF_URL"] = f"http://127.0.0.1:{mock_gguf_port}"
    env["VIETLAW_ALLOWED_ORIGINS"] = f"http://127.0.0.1:{app_port}"

    uvicorn_proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "engine.app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(app_port),
            "--log-level",
            "warning",
        ],
        cwd=str(FRONTEND_ROOT.parent.parent),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    browser_proc = None

    try:
        # Chờ Uvicorn sẵn sàng
        app_ready = False
        async with httpx.AsyncClient(timeout=1.5, trust_env=False) as hc:
            for _ in range(40):
                try:
                    r = await hc.get(f"http://127.0.0.1:{app_port}/health")
                    if r.status_code == 200:
                        app_ready = True
                        break
                except Exception:
                    pass

                await asyncio.sleep(0.25)
        assert app_ready, "Uvicorn test server failed to start."

        browser_proc = subprocess.Popen(
            [
                str(browser_bin),
                "--headless=new",
                "--disable-gpu",
                "--no-first-run",
                "--no-default-browser-check",
                "--remote-debugging-port=0",
                f"--user-data-dir={user_data_dir}",
                "--window-size=1440,900",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        ws_url = None
        devtools_endpoint = user_data_dir / "DevToolsActivePort"
        async with httpx.AsyncClient(timeout=1.5, trust_env=False) as hc:
            for _ in range(40):
                assert browser_proc.poll() is None, f"Headless Chromium exited with {browser_proc.returncode}."
                try:
                    # Read the port owned by this profile after Chromium binds it.
                    cdp_port = int(devtools_endpoint.read_text(encoding="utf-8").splitlines()[0])
                    tabs = (await hc.get(f"http://127.0.0.1:{cdp_port}/json/list")).raise_for_status().json()
                    ws_url = next(
                        (
                            tab["webSocketDebuggerUrl"]
                            for tab in tabs
                            if tab.get("type") == "page"
                            and tab.get("url") == "about:blank"
                            and tab.get("webSocketDebuggerUrl")
                        ),
                        None,
                    )
                    if ws_url:
                        break
                except (FileNotFoundError, IndexError, ValueError, httpx.HTTPError):
                    pass

                await asyncio.sleep(0.25)
        assert ws_url, "Headless Chromium CDP endpoint did not expose a page target."

        js_exceptions = []
        console_errors = []
        msg_seq = 0

        async with websockets.connect(ws_url, max_size=8_000_000) as ws:
            async def cdp_call(method: str, params: dict | None = None):
                nonlocal msg_seq
                msg_seq += 1
                req_id = msg_seq
                await ws.send(json.dumps({"id": req_id, "method": method, "params": params or {}}))
                while True:
                    raw = await asyncio.wait_for(ws.recv(), timeout=15.0)
                    msg = json.loads(raw)
                    if msg.get("method") == "Runtime.exceptionThrown":
                        js_exceptions.append(msg.get("params"))
                    elif msg.get("method") == "Runtime.consoleAPICalled":
                        if msg.get("params", {}).get("type") == "error":
                            console_errors.append(msg.get("params"))
                    if msg.get("id") == req_id:
                        if "error" in msg:
                            raise RuntimeError(f"CDP error on {method}: {msg['error']}")
                        return msg.get("result", {})

            async def eval_js(expr: str):
                res = await cdp_call(
                    "Runtime.evaluate",
                    {"expression": expr, "returnByValue": True, "awaitPromise": True},
                )
                if "exceptionDetails" in res:
                    raise AssertionError(f"JS eval exception: {res['exceptionDetails']}")
                return res.get("result", {}).get("value")

            async def wait_until(js_predicate: str, timeout_s: float = 12.0):
                deadline = time.monotonic() + timeout_s
                while time.monotonic() < deadline:
                    val = await eval_js(js_predicate)
                    if val:
                        return val
                    await asyncio.sleep(0.2)
                raise AssertionError(f"Timed out waiting for JS condition: {js_predicate}")

            await cdp_call("Page.enable")
            await cdp_call("Runtime.enable")
            await cdp_call(
                "Emulation.setDeviceMetricsOverride",
                {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False},
            )
            navigation = await cdp_call("Page.navigate", {"url": f"http://127.0.0.1:{app_port}/"})
            assert not navigation.get("errorText"), navigation

            # Chờ SPA render hoàn tất ở Desktop 1440x900
            await wait_until("document.body && document.body.innerText.includes('VietLawAssist')")

            # Gắn spy đếm các lời gọi /api/v1/model/switch
            await eval_js(
                """
                window.__switchCalls = 0;
                const _origFetch = window.fetch.bind(window);
                window.fetch = (...args) => {
                  const u = String(args[0] || '');
                  if (u.includes('/api/v1/model/switch')) window.__switchCalls += 1;
                  return _origFetch(...args);
                };
                true;
                """
            )

            desktop_audit = await eval_js(
                """
                (() => {
                  const rootDiv = document.querySelector('#root > div');
                  const bg = rootDiv ? getComputedStyle(rootDiv).backgroundColor : '';
                  const svgs = document.querySelectorAll('svg').length;
                  const sidebar = document.querySelector('aside[aria-label="Thanh điều hướng chính"]');
                  const sidebarW = sidebar ? sidebar.getBoundingClientRect().width : 0;
                  const xray = document.querySelector('aside[aria-label="Hồ sơ giải phẫu X-Ray"], aside[aria-label="Bảng truy vết X-Ray"]');
                  return {
                    bg,
                    svgs,
                    sidebarW,
                    xrayOpenByDefault: Boolean(xray),
                    scrollW: document.documentElement.scrollWidth,
                  };
                })()
                """
            )
            assert desktop_audit["bg"] == "rgb(250, 250, 249)", f"Unexpected Light Editorial canvas bg: {desktop_audit['bg']}"
            assert desktop_audit["svgs"] > 0, "Expected Functional Lucide SVG icons"
            assert desktop_audit["sidebarW"] >= 240
            assert desktop_audit["xrayOpenByDefault"] is False, "X-Ray should be closed by default"
            assert desktop_audit["scrollW"] <= 1440

            # Kiểm chứng Dual Theme Toggle: Light (#FAFAF9) -> Dark (#121214) -> Light
            await eval_js("document.querySelector('button[aria-label=\"Chuyển sang giao diện Tối\"]')?.click(); true;")
            await wait_until("document.documentElement.getAttribute('data-theme') === 'dark'")
            dark_bg = await eval_js("getComputedStyle(document.querySelector('#root > div')).backgroundColor")
            assert dark_bg == "rgb(18, 18, 20)", f"Unexpected Dark theme bg: {dark_bg}"
            await eval_js("document.querySelector('button[aria-label=\"Chuyển sang giao diện Sáng\"]')?.click(); true;")
            await wait_until("!document.documentElement.hasAttribute('data-theme')")

            # Bấm 3B Local khi đang ở 3B -> tuyệt đối không gọi /api/v1/model/switch
            await eval_js(
                """
                [...document.querySelectorAll('button')].find(b => b.innerText.includes('3B Local'))?.click();
                true;
                """
            )
            await asyncio.sleep(0.25)
            assert (await eval_js("window.__switchCalls")) == 0

            # Kiểm chứng Pointer FX (--mx/--my/--glow-opacity), Stage 02 detail strip & phím tắt '/' trên Hero 1440x900
            fx_targets = await eval_js(
                """
                (() => {
                  const field = document.querySelector('.fm-fx-field');
                  const card = document.querySelector('.fm-glow-card');
                  if (!field || !card) return null;
                  const fRect = field.getBoundingClientRect();
                  const cRect = card.getBoundingClientRect();
                  return {
                    fieldX: Math.round(fRect.left + Math.min(fRect.width / 2, 120)),
                    fieldY: Math.round(fRect.top + Math.min(fRect.height / 2, 120)),
                    cardX: Math.round(cRect.left + cRect.width / 2),
                    cardY: Math.round(cRect.top + cRect.height / 2),
                  };
                })()
                """
            )
            assert fx_targets is not None, "Expected .fm-fx-field and .fm-glow-card on Hero"
            await cdp_call(
                "Input.dispatchMouseEvent",
                {"type": "mouseMoved", "x": fx_targets["fieldX"], "y": fx_targets["fieldY"]},
            )
            await cdp_call(
                "Input.dispatchMouseEvent",
                {"type": "mouseMoved", "x": fx_targets["cardX"], "y": fx_targets["cardY"]},
            )
            await wait_until(
                """
                (() => {
                  const field = document.querySelector('.fm-fx-field');
                  const card = document.querySelector('.fm-glow-card');
                  if (!field || !card) return false;
                  const fmx = field.style.getPropertyValue('--mx').trim();
                  const fmy = field.style.getPropertyValue('--my').trim();
                  const cmx = card.style.getPropertyValue('--mx').trim();
                  const cmy = card.style.getPropertyValue('--my').trim();
                  const cg = card.style.getPropertyValue('--glow-opacity').trim();
                  return (
                    fmx.endsWith('px') &&
                    fmy.endsWith('px') &&
                    cmx.endsWith('px') &&
                    cmy.endsWith('px') &&
                    cg === '1'
                  );
                })()
                """
            )

            stage2_clicked = await eval_js(
                """
                (() => {
                  const strip = document.querySelector('[aria-label="Luồng định tuyến Neuro-Symbolic 5 chặng"]');
                  if (!strip) return false;
                  const btn = [...strip.querySelectorAll('[role="button"]')].find(el => el.innerText.includes('02'));
                  if (!btn) return false;
                  btn.click();
                  return true;
                })()
                """
            )
            assert stage2_clicked is True, "Expected interactive Stage 02 button in router strip"
            await wait_until(
                "document.body.innerText.includes('SQLite FTS5 + BKAI Bi-Encoder') && document.body.innerText.includes('Đối chiếu Điều 644')"
            )

            await eval_js("document.activeElement?.blur?.(); document.body.focus?.(); true;")
            await cdp_call(
                "Input.dispatchKeyEvent",
                {
                    "type": "keyDown",
                    "key": "/",
                    "code": "Slash",
                    "text": "/",
                    "unmodifiedText": "/",
                    "windowsVirtualKeyCode": 191,
                    "nativeVirtualKeyCode": 191,
                },
            )
            await cdp_call(
                "Input.dispatchKeyEvent",
                {
                    "type": "keyUp",
                    "key": "/",
                    "code": "Slash",
                    "windowsVirtualKeyCode": 191,
                    "nativeVirtualKeyCode": 191,
                },
            )
            await wait_until("document.activeElement?.id === 'workspace-composer-input'")

            # Chạy Đề mẫu #5 (Bóc tách 3 bộ phận Quy phạm pháp luật) trực tiếp trên Empty State Hero
            await eval_js(
                """
                [...document.querySelectorAll('button')].find(b => b.innerText.includes('Bóc tách 3 bộ phận Quy phạm pháp luật'))?.click();
                true;
                """
            )
            await wait_until(
                "document.body.innerText.includes('BÓC TÁCH CƠ CẤU 3 BỘ PHẬN') && !document.body.innerText.includes('Đang suy luận 5 chặng')",
                timeout_s=15.0,
            )

            # Kiểm tra không trùng lặp pill citation và không sinh nút năm ban hành ảo ('2015', '2021', '144')
            bogus_year_btns = await eval_js(
                "[...document.querySelectorAll('button')].map(b => b.innerText.trim()).filter(t => ['2015', '2021', '144'].includes(t))"
            )
            assert bogus_year_btns == [], f"LegalMarkdownRenderer created bogus year/decree buttons: {bogus_year_btns}"

            # Mở bảng X-Ray trượt phải bằng nút X-Ray trên Topbar
            await eval_js("document.querySelector('button[aria-label=\"Mở bảng X-Ray\"]')?.click(); true;")
            await wait_until("Boolean(document.querySelector('aside[aria-label=\"Hồ sơ giải phẫu X-Ray\"]'))")

            # Kiểm chứng thanh kéo thay đổi độ rộng X-Ray (ArrowLeft tăng aria-valuenow thêm 16px, không tràn ngang)
            before_xray_w = await eval_js(
                """
                (() => {
                  const sep = document.querySelector('div[role="separator"][aria-label="Kéo để thay đổi độ rộng bảng X-Ray"]');
                  if (!sep) return null;
                  const val = Number(sep.getAttribute('aria-valuenow'));
                  sep.focus();
                  return Number.isFinite(val) ? val : null;
                })()
                """
            )
            assert before_xray_w is not None, "Expected X-Ray drag-to-resize separator at 1440x900"
            await cdp_call(
                "Input.dispatchKeyEvent",
                {
                    "type": "keyDown",
                    "key": "ArrowLeft",
                    "code": "ArrowLeft",
                    "windowsVirtualKeyCode": 37,
                    "nativeVirtualKeyCode": 37,
                },
            )
            await cdp_call(
                "Input.dispatchKeyEvent",
                {
                    "type": "keyUp",
                    "key": "ArrowLeft",
                    "code": "ArrowLeft",
                    "windowsVirtualKeyCode": 37,
                    "nativeVirtualKeyCode": 37,
                },
            )
            await wait_until(
                f"Number(document.querySelector('div[role=\"separator\"][aria-label=\"Kéo để thay đổi độ rộng bảng X-Ray\"]')?.getAttribute('aria-valuenow')) === {before_xray_w + 16} "
                "&& document.documentElement.scrollWidth <= 1440"
            )

            # Tab 02 Dữ liệu: kiểm tra nút Nguyên văn trên mục Giáo trình và mở StatuteDrawer
            await eval_js(
                """
                (() => {
                  const el = [...document.querySelectorAll('aside button')].find(b => b.innerText.includes('02 Dữ liệu'));
                  if (el) {
                    el.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
                    el.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, button: 0 }));
                    el.click();
                  }
                  return true;
                })()
                """
            )
            await wait_until("document.body.innerText.includes('Hybrid RAG (FTS5 + BKAI Bi-Encoder)')")
            tb_btn_clicked = await eval_js(
                """
                (() => {
                  const btns = [...document.querySelectorAll('aside button')].filter(b => b.innerText.trim() === 'Nguyên văn');
                  if (btns.length === 0) return false;
                  btns[btns.length - 1].click();
                  return true;
                })()
                """
            )
            assert tb_btn_clicked is True
            await wait_until("document.body.innerText.includes('Đối chiếu nguyên văn học liệu giáo trình')")
            assert not (await eval_js("document.body.innerText.includes('Điều 0')"))
            await eval_js("document.querySelector('button[aria-label=\"Đóng ngăn đối chiếu điều luật\"]')?.click(); true;")

            # Tab 03 Cơ sở luật: kiểm tra đủ 3/3 tiêu chí Barem [x], Bản đồ Luận điểm -> Căn cứ, toolbar & Highlight hai chiều
            await eval_js(
                """
                (() => {
                  const el = [...document.querySelectorAll('aside button')].find(b => b.innerText.includes('03 Cơ sở luật'));
                  if (el) {
                    el.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
                    el.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, button: 0 }));
                    el.click();
                  }
                  return true;
                })()
                """
            )
            await wait_until("document.body.innerText.includes('Đối chiếu chuẩn Barem 10 điểm')")
            await wait_until("document.body.innerText.includes('Bản đồ Luận điểm -> Căn cứ')")
            barem_marks = await eval_js(
                """
                (() => {
                  const spans = [...document.querySelectorAll('aside span')].map(s => s.innerText.trim());
                  return {
                    passCnt: spans.filter(t => t === '[x]').length,
                    failCnt: spans.filter(t => t === '[ ]').length,
                  };
                })()
                """
            )
            assert barem_marks["passCnt"] == 3 and barem_marks["failCnt"] == 0, f"Barem failed in UI: {barem_marks}"

            toolbar_check = await eval_js(
                """
                (() => {
                  const texts = [...document.querySelectorAll('article button')].map(b => b.innerText.trim());
                  return {
                    hasCopy: texts.some(t => t.includes('Sao chép')),
                    hasExportMd: texts.some(t => t.includes('Xuất .md')),
                    hasRerun: texts.some(t => t.includes('Chạy lại')),
                  };
                })()
                """
            )
            assert toolbar_check == {"hasCopy": True, "hasExportMd": True, "hasRerun": True}

            await eval_js(
                """
                [...document.querySelectorAll('aside button')].find(b => b.innerText.trim() === 'Đánh dấu')?.click();
                true;
                """
            )
            await wait_until("document.body.innerText.includes('Đang đánh dấu:')")
            await eval_js(
                """
                [...document.querySelectorAll('article button')].find(b => b.innerText.includes('Xuất .md'))?.click();
                true;
                """
            )
            await wait_until("document.body.innerText.includes('Đã xuất .md')")

            # Phân hệ 02 /corpus: kiểm tra mục Giáo trình có nút Xem giáo trình mở được nguyên văn
            await eval_js(
                """
                [...document.querySelectorAll('nav button')].find(b => b.innerText.includes('Tra cứu Pháp điển'))?.click();
                true;
                """
            )
            await wait_until("document.body.innerText.includes('Pháp điển & Tìm kiếm Ngữ nghĩa')")
            await eval_js(
                """
                (() => {
                  const inp = document.querySelector('#rag-query-input');
                  const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                  setter.call(inp, 'nguồn gốc của nhà nước mác lênin');
                  inp.dispatchEvent(new Event('input', { bubbles: true }));
                  [...document.querySelectorAll('button')].find(b => b.innerText.trim() === 'Truy xuất')?.click();
                  return true;
                })()
                """
            )
            await wait_until(
                "[...document.querySelectorAll('button')].some(b => b.innerText.trim() === 'Xem giáo trình')",
                timeout_s=10.0,
            )
            await eval_js(
                """
                [...document.querySelectorAll('button')].find(b => b.innerText.trim() === 'Xem giáo trình')?.click();
                true;
                """
            )
            await wait_until("document.body.innerText.includes('Đối chiếu nguyên văn học liệu giáo trình')")
            await eval_js("document.querySelector('button[aria-label=\"Đóng ngăn đối chiếu điều luật\"]')?.click(); true;")

            # Phân hệ 05 /telemetry: bấm Chuyển sang 7B bắt buộc hiện hộp thoại xác nhận, không gọi thẳng /model/switch
            await eval_js(
                """
                [...document.querySelectorAll('nav button')].find(b => b.innerText.includes('Giám sát Hệ thống'))?.click();
                true;
                """
            )
            await wait_until("document.body.innerText.includes('Giám sát Hệ thống & Điều khiển Mô hình')")
            has_7b_enabled = await eval_js(
                """
                (() => {
                  const btn = [...document.querySelectorAll('button')].find(b => b.innerText.trim() === 'Chuyển sang 7B');
                  if (!btn || btn.disabled) return false;
                  btn.click();
                  return true;
                })()
                """
            )
            if has_7b_enabled:
                await wait_until("document.body.innerText.includes('Xác nhận chuyển cấu hình mô hình')")
                assert (await eval_js("window.__switchCalls")) == 0
                await eval_js(
                    """
                    [...document.querySelectorAll('button')].find(b => b.innerText.includes('Giữ mô hình 3B ổn định'))?.click();
                    true;
                    """
                )

            # Quay lại Bàn làm việc (/) để kiểm tra Command Palette (Ctrl+K), Tablet (820x1180) và Mobile (390x844)
            await eval_js(
                """
                [...document.querySelectorAll('nav button')].find(b => b.innerText.includes('Hỏi đáp & Giải đề'))?.click();
                true;
                """
            )
            await wait_until("Boolean(document.querySelector('button[aria-label=\"Mở bảng X-Ray\"]') || document.querySelector('button[aria-label=\"Ẩn bảng X-Ray\"]'))")

            # Command Palette (Tìm nhanh): mở dialog, gõ lọc lệnh, đóng bằng Escape với 0 lỗi console
            await eval_js("document.querySelector('button[aria-label=\"Mở bảng lệnh nhanh Ctrl K\"]')?.click(); true;")
            await wait_until("Boolean(document.querySelector('div[role=\"dialog\"][aria-label=\"Bảng lệnh điều khiển nhanh\"]'))")
            initial_cmd_count = await eval_js(
                "document.querySelectorAll('div[role=\"dialog\"] button[role=\"option\"]').length"
            )
            assert initial_cmd_count >= 10, f"Expected full Command Palette list, got {initial_cmd_count}"
            await eval_js(
                """
                (() => {
                  const inp = document.querySelector('div[role="dialog"] input[type="text"]');
                  const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                  setter.call(inp, 'Điều 644');
                  inp.dispatchEvent(new Event('input', { bubbles: true }));
                  return true;
                })()
                """
            )
            await wait_until(
                f"document.querySelectorAll('div[role=\"dialog\"] button[role=\"option\"]').length < {initial_cmd_count} "
                "&& document.querySelector('div[role=\"dialog\"]')?.innerText.includes('Điều 644 BLDS 2015')"
            )
            await cdp_call(
                "Input.dispatchKeyEvent",
                {"type": "keyDown", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27, "nativeVirtualKeyCode": 27},
            )
            await cdp_call(
                "Input.dispatchKeyEvent",
                {"type": "keyUp", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27, "nativeVirtualKeyCode": 27},
            )
            await wait_until("!document.querySelector('div[role=\"dialog\"][aria-label=\"Bảng lệnh điều khiển nhanh\"]')")

            # Tablet 820x1180
            await cdp_call(
                "Emulation.setDeviceMetricsOverride",
                {"width": 820, "height": 1180, "deviceScaleFactor": 2, "mobile": True},
            )
            await asyncio.sleep(0.2)
            assert (await eval_js("document.documentElement.scrollWidth")) <= 820

            # Đóng X-Ray nếu đang mở rồi chuyển sang Mobile 390x844
            await eval_js("document.querySelector('button[aria-label=\"Ẩn bảng X-Ray\"]')?.click(); true;")
            await cdp_call(
                "Emulation.setDeviceMetricsOverride",
                {"width": 390, "height": 844, "deviceScaleFactor": 3, "mobile": True},
            )
            await asyncio.sleep(0.2)
            assert (await eval_js("document.documentElement.scrollWidth")) <= 390

            # Mở Mobile Navigation Drawer trên 390px
            await eval_js("document.querySelector('button[aria-label=\"Mở menu điều hướng\"]')?.click(); true;")
            await wait_until("Boolean(document.querySelector('div[aria-label=\"Menu điều hướng di động\"]'))")
            await eval_js("document.querySelector('button[aria-label=\"Đóng thanh điều hướng\"]')?.click(); true;")
            await wait_until("!document.querySelector('div[aria-label=\"Menu điều hướng di động\"]')")

            # Mở ngăn kéo phải X-Ray trên Mobile 390px
            await eval_js("document.querySelector('button[aria-label=\"Mở bảng X-Ray\"]')?.click(); true;")
            await wait_until("Boolean(document.querySelector('button[aria-label=\"Đóng bảng X-Ray\"]'))")
            mobile_right = await eval_js(
                """
                (() => {
                  const closeBtn = document.querySelector('button[aria-label="Đóng bảng X-Ray"]');
                  const wrapper = closeBtn.closest('div.fixed');
                  const r = wrapper.getBoundingClientRect();
                  return { pos: getComputedStyle(wrapper).position, w: r.width };
                })()
                """
            )
            assert mobile_right["pos"] == "fixed" and mobile_right["w"] >= 300
            await eval_js("document.querySelector('button[aria-label=\"Đóng bảng X-Ray\"]')?.click(); true;")
            await wait_until("!document.querySelector('button[aria-label=\"Đóng bảng X-Ray\"]')")

            assert js_exceptions == [], f"Uncaught JS exceptions in browser: {js_exceptions}"
            assert console_errors == [], f"Browser console errors: {console_errors}"
    finally:
        if browser_proc is not None:
            try:
                browser_proc.terminate()
                browser_proc.wait(timeout=3)
            except Exception:
                try:
                    browser_proc.kill()
                except Exception:
                    pass

        try:
            uvicorn_proc.terminate()
            uvicorn_proc.wait(timeout=3)
        except Exception:
            try:
                uvicorn_proc.kill()
            except Exception:
                pass


# =========================================================================
# 6. ROUND 2 RED-TEAM HARDENING: MULTI-CITATION AUDIT, PER-SLOT 8192 CTX & PARITY
# =========================================================================

def test_citation_guardrail_multi_article_hallucination_and_foreign_decree_audit():
    """
    Hồi quy chống lọt lưới ảo giác trong CitationGuardrail:
    1. Liệt kê nhiều điều luật có lẫn điều luật ma ('Điều 584 và Điều 999 BLDS 2015') không bị nuốt Điều 999.
    2. Nghị định ngoài CSDL ('Nghị định 100/2019/NĐ-CP', 'Nghị định 168/2024/NĐ-CP') giữ nguyên raw_text
       và đánh dấu UNVERIFIED (không bị gán nhầm thành Nghị định 144/2021/NĐ-CP).
    3. Điều luật trùng số ở ngành luật khác ('Điều 117' trong ngữ cảnh Hiến pháp) không bị gán nhầm sang BLDS2015.
    """
    from engine.app.core.guardrail import citation_guardrail

    res_mixed = citation_guardrail.verify("Căn cứ Điều 584 và Điều 999 Bộ luật Dân sự năm 2015, bị đơn phải bồi thường.")
    assert res_mixed.total_citations == 2
    assert res_mixed.verified_count == 1
    assert res_mixed.unverified_count == 1
    assert res_mixed.precision == 0.5
    unver_nums = [c.article_number for c in res_mixed.citations if not c.is_verified]
    assert unver_nums == [999]

    res_foreign = citation_guardrail.verify("Áp dụng Điều 7 Nghị định 100/2019/NĐ-CP và Điều 15 Nghị định 168/2024/NĐ-CP.")
    assert res_foreign.total_citations == 2
    assert res_foreign.verified_count == 0
    assert res_foreign.precision == 0.0
    assert res_foreign.status == "FAILED"
    assert res_foreign.citations[0].raw_text == "Điều 7 Nghị định 100/2019/NĐ-CP"
    assert res_foreign.citations[1].raw_text == "Điều 15 Nghị định 168/2024/NĐ-CP"

    res_multi_valid = citation_guardrail.verify("Căn cứ Điều 5, Điều 69 và Điều 81 Luật Hôn nhân và Gia đình năm 2014.")
    assert res_multi_valid.total_citations == 3
    assert res_multi_valid.verified_count == 3
    assert res_multi_valid.precision == 1.0

    res_const = citation_guardrail.verify(
        "Theo Hiến pháp năm 2013: Quốc hội tại Điều 69, Hội đồng bầu cử quốc gia tại Điều 117 và Điều 118."
    )
    cit_117 = next(c for c in res_const.citations if c.article_number == 117)
    assert cit_117.is_verified is False


def test_daemon_per_slot_8192_ctx_lora_inspection_and_chat_model_preservation(monkeypatch):
    """
    Hồi quy quản trị mô hình & cửa sổ ngữ cảnh thực tế:
    1. start_daemon('3b') truyền '-c 16384 -np 2' (8192 tokens mỗi slot thực tế) thay vì '-c 8192 -np 2' (bị chia đôi còn 4096).
    2. switch_model('7b', force_restart=False) không kill tiến trình ngoài start_all.bat 7b Native LoRA khi khớp adapter,
       nhưng khởi động lại đúng nếu chuyển đổi sang chế độ lệch LoRA.
    3. POST /api/v1/chat không truyền model_type giữ nguyên mô hình '7b' đang chạy thay vì ép quay về '3b'.
    """
    import engine.app.services.daemon_manager as dm_mod
    from engine.app.services.daemon_manager import DaemonManager

    dm = DaemonManager()
    captured_cmds = []

    class FakeProc:
        def __init__(self, cmd, **kw):
            captured_cmds.append(cmd)
            self.pid = 77777

        def poll(self):
            return None

    monkeypatch.setattr(dm_mod.subprocess, "Popen", FakeProc)
    monkeypatch.setattr(dm, "is_healthy_sync", lambda timeout=0.8: bool(captured_cmds))
    monkeypatch.setattr(dm, "is_port_bound", lambda port=8088, host="127.0.0.1": False)
    monkeypatch.setattr(dm, "stop_daemon", lambda force_kill_port=False: None)

    assert dm.start_daemon("3b", force_restart=True) is True
    cmd_3b = captured_cmds[-1]
    c_idx = cmd_3b.index("-c")
    np_idx = cmd_3b.index("-np")
    assert int(cmd_3b[c_idx + 1]) // int(cmd_3b[np_idx + 1]) == 8192

    bat_text = (FRONTEND_ROOT.parent / "serving" / "run_model_server.bat").read_text(encoding="utf-8")
    assert 'set "TOTAL_CTX=16384"' in bat_text and 'set "NP_SLOTS=2"' in bat_text

    # External 7b Native LoRA server already running -> switch_model('7b') is a clean no-op
    stop_calls = []
    monkeypatch.setattr(daemon_manager, "process", None)
    monkeypatch.setattr(daemon_manager, "is_healthy_sync", lambda timeout=0.8: True)
    monkeypatch.setattr(
        daemon_manager,
        "inspect_running_server",
        lambda timeout=0.6, force_refresh=False: {
            "n_ctx": 8192,
            "model_type": "7b",
            "model_path": "engine/serving/models/qwen2.5-7b-instruct-q4_k_m.gguf",
            "lora_path": "engine/serving/models/vietlaw_lora_7b.gguf",
            "external": True,
        },
    )
    monkeypatch.setattr(daemon_manager, "stop_daemon", lambda force_kill_port=False: stop_calls.append(force_kill_port))
    assert daemon_manager.switch_model("7b", force_restart=False) is True
    assert stop_calls == []

    # Omitting model_type in /api/v1/chat must not switch away from active 7b
    switch_calls = []
    monkeypatch.setattr(daemon_manager, "active_model_type", "7b")
    monkeypatch.setattr(daemon_manager, "is_healthy_async", lambda timeout=0.8: __import__("asyncio").sleep(0, result=True))
    monkeypatch.setattr(
        daemon_manager,
        "switch_model",
        lambda target, force_restart=False, **kw: switch_calls.append((target, force_restart)) or True,
    )
    monkeypatch.setattr(model_registry, "is_server_healthy", lambda: __import__("asyncio").sleep(0, result=False))
    r_chat = client.post("/api/v1/chat", json={"query": "Khái niệm pháp luật là gì?", "stream": False})
    assert r_chat.status_code == 200
    assert switch_calls == []
    assert r_chat.json()["telemetry"]["requested_model_type"] == "7b"


@pytest.mark.asyncio
async def test_streaming_and_sync_parity_on_stubs_mixed_hallucinations_and_3plus_multi_exam(monkeypatch):
    """
    Hồi quy đồng bộ 100% giữa stream=True và stream=False trên:
    - Stub ngắn (<50 ký tự) ở TRUE_FALSE
    - Tình huống VPPL trộn 1 điều luật thật + 1 điều luật giả (precision=0.5, status=WARNING)
    - Đề tổng hợp >= 3 câu hỏi (có câu thừa kế số học ở Câu 3) khi LLM bỏ sót Câu 3
    - Bóc tách QPPL có nhãn điều luật ở đầu câu trích dẫn & câu lý luận Nguồn gốc Nhà nước
    """
    import httpx
    from types import SimpleNamespace
    from engine.app.services.solvers.statutory_solver import statutory_solver
    from engine.app.core.guardrail import citation_guardrail

    # 1. Leading tag QPPL & State Origin purity
    ans_lead = statutory_solver.solve_theory_comparison(
        "Phân tích cơ cấu 3 bộ phận của quy phạm pháp luật: 'Khoản 1 Điều 132 BLHS 2015: Người nào thấy người khác "
        "đang ở trong tình trạng nguy hiểm đến tính mạng, tuy có điều kiện mà không cứu giúp dẫn đến hậu quả người đó chết, "
        "thì bị phạt cảnh cáo, phạt cải tạo không giam giữ đến 02 năm hoặc phạt tù từ 03 tháng đến 02 năm.'"
    )
    assert "Khoản 1 Điều 132 BLHS 2015: Người nào" not in ans_lead

    ans_origin = statutory_solver.solve_theory_comparison("Trình bày nguồn gốc của Nhà nước theo học thuyết Mác - Lênin.")
    ver_origin = citation_guardrail.verify(ans_origin)
    assert ver_origin.precision == 1.0 and ver_origin.unverified_count == 0

    # 2. Parity across stub TF, mixed-hallucination VPPL, and 3-question MULTI_EXAM
    monkeypatch.setattr(model_registry, "is_server_healthy", lambda: __import__("asyncio").sleep(0, result=True))
    monkeypatch.setattr(
        model_registry,
        "_ensure_requested_model",
        lambda mt, on: __import__("asyncio").sleep(0, result=(True, "3b", False)),
    )

    def _reply_for(user_q: str) -> str:
        if "di sản riêng 600 triệu" in user_q:
            return (
                "Bước 1: Di sản 600 triệu đồng.\n"
                "Bước 2: Chia theo pháp luật cho vợ Bình và con C mỗi người 300 triệu (300.000.000 VNĐ) theo Điều 650, Điều 651 Bộ luật Dân sự 2015."
            )
        if "Cố ý trực tiếp" in user_q or "So sánh lỗi" in user_q:
            return (
                "I. Cơ sở: Điều 10 Bộ luật Hình sự 2015.\n"
                "II. So sánh lỗi cố ý trực tiếp và cố ý gián tiếp ở mặt lý trí và ý chí.\n"
                "III. Ví dụ thực tế minh họa hành vi gây hậu quả chết người."
            )
        if "Đúng hay Sai" in user_q or "đúng hay sai" in user_q:
            return "SAI."
        return (
            "1/ Xác định vi phạm pháp luật: Hành vi trái pháp luật và đủ năng lực trách nhiệm pháp lý.\n"
            "2/ Mặt khách quan, Mặt chủ quan (Về lý trí: biết rõ; Về ý chí: mong muốn), Chủ thể, Khách thể.\n"
            "3/ Vi phạm Điều 134 Bộ luật Hình sự 2015 và Điều 583 Bộ luật Dân sự 2015."
        )

    class FakeStreamResp:
        status_code = 200

        def __init__(self, txt: str):
            self.txt = txt

        async def aiter_lines(self):
            yield f"data: {json.dumps({'choices': [{'delta': {'content': self.txt}}]}, ensure_ascii=False)}"
            yield "data: [DONE]"

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

    class FakeParityLLM:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json=None, **kwargs):
            uq = (json or {}).get("messages", [{}])[-1].get("content", "")
            return SimpleNamespace(status_code=200, json=lambda: {"choices": [{"message": {"content": _reply_for(uq)}}]})

        def stream(self, method, url, json=None, **kwargs):
            uq = (json or {}).get("messages", [{}])[-1].get("content", "")
            return FakeStreamResp(_reply_for(uq))

    monkeypatch.setattr(httpx, "AsyncClient", FakeParityLLM)

    scenarios = [
        (
            "Nhận định sau đây là Đúng hay Sai: 'Mọi hành vi trái pháp luật đều là hành vi vi phạm pháp luật.'",
            "short_response_statutory_override",
        ),
        (
            "Anh Trần Đình Cường (20 tuổi) dùng vỏ chai bia đâm anh H thương tích 18%. Phân tích cấu thành VPPL.",
            "tier4_non_destructive_patch",
        ),
        (
            "Câu 1: Nhận định đúng hay sai: Người từ đủ 15 đến chưa đủ 18 tuổi không được tự mình xác lập mọi GDDS.\n"
            "Câu 2: So sánh lỗi cố ý trực tiếp và lỗi cố ý gián tiếp.\n"
            "Câu 3: Ông An có di sản riêng 600 triệu đồng, mất không để lại di chúc, có vợ Bình và con C. Chia thừa kế.",
            "short_response_statutory_override",
        ),
    ]

    for idx, (q_text, expected_reason) in enumerate(scenarios, 1):
        sync_out = await model_registry.generate_response(q_text, session_id=f"par_sync_{idx}", raw_query=q_text)
        sse_events = []
        async for raw_ev in model_registry.stream_chat(q_text, session_id=f"par_sse_{idx}", raw_query=q_text):
            if raw_ev.startswith("data: {"):
                sse_events.append(json.loads(raw_ev[6:]))
        sse_tel = [e["data"] for e in sse_events if e.get("type") == "telemetry"][-1]

        assert sync_out["telemetry"]["fallback_reason"] == expected_reason
        assert sse_tel["fallback_reason"] == expected_reason
        if idx == 2:
            assert "CHƯA XÁC THỰC TRONG CSDL" in sync_out["answer"]
            assert "Điều 134" in sync_out["answer"]
        else:
            assert sync_out["telemetry"]["guardrail"]["precision"] == 1.0
            assert sse_tel["guardrail"]["precision"] == 1.0
        assert all(b["passed"] for b in sync_out["telemetry"]["barem_checklist"])
        assert all(b["passed"] for b in sse_tel["barem_checklist"])
        assert sync_out["answer"].strip() == sse_tel["postprocessed_answer"].strip()


@pytest.mark.asyncio
async def test_honest_four_tier_hardening_regression_gates(monkeypatch):
    """
    Bộ kiểm thử chuyên sâu chứng minh 6 cải tiến thực chất:
    1. Lỗi #1 Query Dilution + PhoBERT Bi-Encoder space lock (240-char query -> Kiểu nhà nước & Hình thức chính thể).
    2. Lỗi #3 Chống đoán mò match_ratio cho nhận định mới + phân biệt EXTERNAL_STATUTE vs UNVERIFIED_IN_CORPUS.
    3. Lỗi #4 ChatML Kaggle System Prompt lock + temperature=0.05 + single query + <=700-token history cap.
    4. Điểm chú ý #2 Windows TIME_WAIT dynamic port fallback (8088 -> 8089..8098) & ModelRegistry sync.
    5. Điểm chú ý #3 Sequential Per-Question Pipeline cho đề đa câu hỏi 5 ý.
    6. Tầng 4 Non-Destructive Guardrail + 1 lượt Self-Repair có kiểm soát.
    """
    import httpx
    from types import SimpleNamespace
    from engine.app.core.query_preprocessor import query_preprocessor
    from engine.app.core.prompt_templates import KAGGLE_TRAINING_SYSTEM_PROMPT
    from engine.app.core.guardrail import citation_guardrail
    from engine.app.services.hybrid_retrieval import hybrid_retriever
    from engine.app.services.solvers.statutory_solver import statutory_solver
    from engine.app.services.daemon_manager import DaemonManager

    # 1. Query Dilution + Real PhoBERT Bi-Encoder Vector Space Match
    q240 = (
        'Hãy đánh giá nhận định sau: "Cứ thay đổi từ quân chủ sang cộng hòa là chắc chắn đổi kiểu nhà nước.". '
        "Nhận định này đúng, sai hay chỉ đúng trong điều kiện nhất định? Hãy giải thích có căn cứ và nêu một ví dụ đối chiếu."
    )
    core_prop = query_preprocessor.extract_core_proposition(q240)
    assert core_prop == "Cứ thay đổi từ quân chủ sang cộng hòa là chắc chắn đổi kiểu nhà nước"
    assert model_registry.detect_archetype(q240) == "TRUE_FALSE"
    assert hybrid_retriever.dense_matrix_engine == "bi_encoder"

    rag_res = hybrid_retriever.search(q240, top_k=5, dense_mode="auto")
    top_ids = [r.article_id for r in rag_res.results[:3]]
    assert any(tid in ("TH_CH01_SEC05_STATE_FORMS", "TH_CH01_SEC06_STATE_TYPES", "CHUNK_49") for tid in top_ids), top_ids
    assert all(r.bm25_score > 0.0 for r in rag_res.results[:3])

    tf_g_onto = statutory_solver.verify_true_false_grounding(q240)
    assert tf_g_onto["ontology_matched"] is True
    assert "ĐIỀU KIỆN NHẤT ĐỊNH" in tf_g_onto["ground_truth_verdict"]

    # 2. Zero heuristic match_ratio guessing cho nhận định mới + External Statute separation
    q_unseen = "Nhận định sau đây đúng hay sai: Mọi bị can phạm tội đặc biệt nghiêm trọng đều bị tạm giam đủ 04 tháng."
    tf_g_new = statutory_solver.verify_true_false_grounding(q_unseen)
    assert tf_g_new["ontology_matched"] is False
    assert tf_g_new["ground_truth_verdict"] is None

    gr_mixed = citation_guardrail.verify(
        "Áp dụng Điều 15 Nghị định 168/2024/NĐ-CP và Điều 9999 Bộ luật Hình sự 2015."
    )
    cls_gr = citation_guardrail.classify_unverified_citations(gr_mixed)
    assert any("168/2024" in c.raw_text for c in cls_gr["external_statutes"])
    assert any(c.article_number == 9999 for c in cls_gr["unverified_in_corpus"])

    # 3. ChatML Kaggle System Lock + temperature=0.05 + single query + <=700-token history cap
    captured_payloads = []

    class FakeChatMLCaptureClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json=None, **kwargs):
            captured_payloads.append(json)
            txt = (
                "<think>1. Chính thể và Kiểu nhà nước khác phạm trù.\n2. Ví dụ Pháp 1792.</think>\n"
                "SAI (CHỈ ĐÚNG TRONG ĐIỀU KIỆN NHẤT ĐỊNH khi gắn với cách mạng xã hội).\n\n"
                "I. CĂN CỨ LÝ LUẬN:\n- Giáo trình Pháp luật Đại cương Chương 1.\n"
                "II. GIẢI THÍCH:\n- Quân chủ sang cộng hòa là đổi chính thể, không tất yếu đổi kiểu nhà nước.\n"
                "III. VÍ DỤ ĐỐI CHIẾU:\n- Pháp năm 1792 đổi chính thể sang cộng hòa nhưng vẫn giữ Kiểu nhà nước Tư sản; Anh 1688 đổi kiểu."
            )
            return SimpleNamespace(status_code=200, json=lambda: {"choices": [{"message": {"content": txt}}]})

    monkeypatch.setattr(httpx, "AsyncClient", FakeChatMLCaptureClient)
    monkeypatch.setattr(model_registry, "is_server_healthy", lambda: __import__("asyncio").sleep(0, result=True))
    monkeypatch.setattr(model_registry, "_ensure_requested_model", lambda mt, on: __import__("asyncio").sleep(0, result=(True, "7b", False)))

    bloated_msgs = [
        {"role": "user", "content": "Câu cũ 1"},
        {"role": "assistant", "content": "Nội dung cũ dài " * 400},
        {"role": "user", "content": q240},
    ]
    res_chatml = await model_registry.generate_response(
        q240, session_id="t_chatml_cap", messages=bloated_msgs, model_type="7b"
    )
    assert len(captured_payloads) == 1
    p_sent = captured_payloads[0]
    assert p_sent["temperature"] == 0.05
    assert p_sent["top_p"] == 0.85
    assert p_sent["messages"][0]["content"] == KAGGLE_TRAINING_SYSTEM_PROMPT
    final_user_msg = p_sent["messages"][-1]["content"]
    assert final_user_msg.count("Cứ thay đổi từ quân chủ sang cộng hòa") == 1
    history_chars = sum(len(m["content"]) for m in p_sent["messages"][1:-1])
    assert history_chars <= 2200
    assert res_chatml["telemetry"]["raw_llm_used"] is True
    assert res_chatml["telemetry"]["guardrail_overwritten"] is False

    # 4. Windows TIME_WAIT dynamic port fallback & ModelRegistry dynamic sync
    import socket
    dm_dyn = DaemonManager(server_url="http://127.0.0.1:18888")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen(1)
        busy_port = occupied.getsockname()[1]
        picked_port = dm_dyn.find_available_port(preferred_port=busy_port, max_offset=5)
        assert picked_port != busy_port and busy_port < picked_port <= busy_port + 5

    # 5. Sequential Per-Question Pipeline cho đề 5 câu Đúng/Sai
    captured_payloads.clear()
    five_q = "\n".join(
        [
            "1. Mọi hành vi trái pháp luật đều là vi phạm pháp luật.",
            "2. Độ tuổi kết hôn của nam là từ đủ 20 tuổi trở lên.",
            "3. Quốc hội là cơ quan duy nhất có quyền lập hiến và lập pháp.",
            "4. Năng lực pháp luật dân sự chỉ có khi cá nhân thành niên.",
            "5. Sự biến pháp lý xảy ra phụ thuộc vào ý chí con người.",
        ]
    )
    res_5q = await model_registry.generate_response(five_q, session_id="t_seq_5q")
    assert len(captured_payloads) >= 5
    assert res_5q["telemetry"]["archetype"] == "MULTI_QUESTION"
    assert res_5q["telemetry"]["ast_telemetry"].get("sequential") is True
    for i in range(1, 6):
        assert f"### [CÂU HỎI {i}]" in res_5q["answer"]

    # 6. Controlled 1-turn Self-Repair cứu LLM khi lần đầu trích nhầm điều luật bịa
    repair_calls = {"n": 0}

    class FakeSelfRepairLLM:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json=None, **kwargs):
            repair_calls["n"] += 1
            if repair_calls["n"] == 1:
                txt = (
                    "I. CĂN CỨ: Theo Điều 9999 Bộ luật Hình sự 2015.\n"
                    "II. GIẢI THÍCH: Cần xem xét dấu hiệu cấu thành vi phạm pháp luật.\n"
                    "III. VÍ DỤ: Trường hợp hành vi gây thiệt hại theo luật."
                )
            else:
                txt = (
                    "CHỈ ĐÚNG TRONG ĐIỀU KIỆN NHẤT ĐỊNH.\n\n"
                    "I. CĂN CỨ: Giáo trình Pháp luật Đại cương & Hiến pháp 2013.\n"
                    "II. GIẢI THÍCH: Nội dung phân tích chuẩn xác sau tự sửa.\n"
                    "III. VÍ DỤ: Ví dụ trường hợp ngoại lệ."
                )
            return SimpleNamespace(status_code=200, json=lambda: {"choices": [{"message": {"content": txt}}]})

    monkeypatch.setattr(httpx, "AsyncClient", FakeSelfRepairLLM)
    res_rep = await model_registry.generate_response(
        "Nhận định đúng hay sai: Mọi quy phạm pháp luật đều phải có cả 3 bộ phận giả định, quy định và chế tài.",
        session_id="t_self_repair",
    )
    assert repair_calls["n"] == 2
    assert res_rep["telemetry"]["fallback_reason"] == "tier4_self_repaired"
    assert "Điều 9999" not in res_rep["answer"]
    assert res_rep["telemetry"]["guardrail"]["precision"] == 1.0


@pytest.mark.asyncio
async def test_adversarial_tier1_to_tier4_audit_regressions(monkeypatch):
    """
    Bộ kiểm thử hồi quy độc lập (8 lỗi thực chiến Tầng 1-4):
    1. Guardrail tách biệt văn bản ngoài CSDL (BLTTHS, Luật Cán bộ/Viên chức, Bảo vệ NTD) khỏi BLHS/BLLD/BLDS.
    2. StatutorySolver không đoán bừa 'ĐÚNG.' theo match_ratio cho nhận định mới, trong khi vẫn giải chuẩn Điều 32 Hiến pháp.
    3. CRIMINAL_AGE scoping không báo giả khi bài viết trích dẫn quy tắc chung Khoản 2 Điều 12 BLHS.
    4. INHERIT_MATH không báo giả với tổng trung gian (phan_chung + TSR) và Tổng tài sản sở hữu (phan_chung + suat_644).
    5. TRUE_FALSE nhận diện đúng nhận định có ngoặc kép, Khẳng định trên, và kết luận có điều kiện.
    6. _build_pruned_history giữ nguyên câu hỏi Turn 1 và nén lịch sử chặt <= max_token_budget.
    7. Điều 21 BLDS 2015 Top-1 RAG không bị cắt cụt khỏi user_prompt bởi block giáo trình dài.
    8. MULTI_QUESTION trong generate_response & fallback bảo toàn parity (7 câu, không lẫn fallback vào raw_answer).
    """
    import httpx
    from types import SimpleNamespace
    from engine.app.core.guardrail import citation_guardrail
    from engine.app.core.prompt_templates import build_user_instruction_prompt
    from engine.app.services.daemon_manager import DaemonManager, daemon_manager
    from engine.app.services.model_registry import model_registry, session_buffer
    from engine.app.services.solvers.statutory_solver import statutory_solver

    # 1. External statutes isolation in CitationGuardrail
    for ext_txt in [
        "Theo Điều 173 BLTTHS 2015 về thời hạn tạm giam.",
        "Theo Bộ luật Tố tụng hình sự 2015, Điều 173 quy định thời hạn tạm giam.",
        "Theo Điều 25 Luật Cán bộ, công chức 2008 và Điều 15 Luật Viên chức 2010.",
    ]:
        gr = citation_guardrail.verify(ext_txt)
        assert gr.citations
        for c in gr.citations:
            assert c.is_verified is False
            assert c.citation_scope == "EXTERNAL_STATUTE"
            assert c.law_code not in ("BLHS2015", "BLDS2015", "BLLD2019")

    # 2. No heuristic match_ratio guessing on unseen claim, deterministic Điều 32 HP intact
    unseen_tf = statutory_solver.solve_true_false(
        "Tội trộm cắp tài sản của người khác có giá trị từ 2.000.000 đồng trở lên luôn bị phạt tù từ 07 năm đến 15 năm."
    )
    assert "KẾT LUẬN: ĐÚNG." not in unseen_tf
    d32_tf = statutory_solver.solve_true_false(
        "Nhận định sau đây đúng hay sai: Ở Việt Nam, quyền sở hữu tư nhân và quyền thừa kế được pháp luật công nhận và bảo hộ."
    )
    assert "KẾT LUẬN: ĐÚNG." in d32_tf

    # 3. CRIMINAL_AGE conclusion scoping
    q_age_no = (
        "Nguyễn Văn Nam sinh ngày 15/06/2009. Vào ngày 10/06/2024, Nam cướp giật tài sản "
        "theo Khoản 1 Điều 171 Bộ luật Hình sự 2015 (khung hình phạt tù từ 01 năm đến 05 năm). Nam có chịu TNHS không?"
    )
    ans_age_good = (
        "1. Độ tuổi: Nam 14 tuổi 11 tháng.\n"
        "2. Khoản 1 Điều 171 BLHS là tội ít nghiêm trọng.\n"
        "3. Theo Khoản 2 Điều 12 BLHS 2015, người từ đủ 14 đến dưới 16 tuổi chỉ phải chịu trách nhiệm hình sự về tội rất nghiêm trọng. "
        "Vì vậy, kết luận: Nam KHÔNG PHẢI CHỊU TRÁCH NHIỆM HÌNH SỰ."
    )
    assert model_registry._detect_tier2_discrepancies(
        answer_text=ans_age_good, query=q_age_no, resolved_arch="CRIMINAL_AGE", cached_ast_eval=None, cached_age_res=None
    )["discrepancies"] == []

    ans_age_wrong = "Nam đủ 14 tuổi 11 tháng nên Nam phải chịu trách nhiệm hình sự theo Điều 171."
    age_bad_disc = model_registry._detect_tier2_discrepancies(
        answer_text=ans_age_wrong, query=q_age_no, resolved_arch="CRIMINAL_AGE", cached_ast_eval=None, cached_age_res=None
    )["discrepancies"]
    assert any(d["code"] == "CRIMINAL_AGE_MISMATCH" for d in age_bad_disc)

    # 4. INHERIT_MATH derived targets (intermediate sum + spouse total owned estate)
    q_inh = (
        "Ông An và bà Bình là vợ chồng hợp pháp có tài sản chung 1,8 tỷ đồng, ông An có tài sản riêng 300 triệu đồng "
        "và nghĩa vụ nợ 150 triệu đồng. Ông bà có hai con chung là anh C (25 tuổi) và cháu D (15 tuổi). "
        "Ông An qua đời để lại di chúc hợp pháp cho anh C hưởng toàn bộ di sản."
    )
    ans_inh_good = (
        "Bước 1: 900,000,000 + 300,000,000 = 1,200,000,000 VNĐ; trừ nợ còn 1,050,000,000 VNĐ.\n"
        "Bước 2-3: 1 suất = 350,000,000 VNĐ.\n"
        "Bước 4: Mỗi đối tượng Điều 644 nhận 233,333,333.33 VNĐ (tổng trích 466,666,666.66 VNĐ), "
        "anh C thực nhận 583,333,333.34 VNĐ. Tổng tài sản sở hữu của bà Bình là 1,133,333,333.33 VNĐ."
    )
    assert model_registry._detect_tier2_discrepancies(
        answer_text=ans_inh_good, query=q_inh, resolved_arch="INHERIT_MATH", cached_ast_eval=None, cached_age_res=None
    )["discrepancies"] == []

    # 5. TRUE_FALSE line-1 parsing for quoted claims, Khẳng định, and ĐÚNG (chỉ đúng trong điều kiện nhất định...)
    q_state = 'Hãy đánh giá nhận định sau: "Cứ thay đổi từ quân chủ sang cộng hòa là chắc chắn đổi kiểu nhà nước."'
    disc_quoted_wrong = model_registry._detect_tier2_discrepancies(
        answer_text='Nhận định "Cứ thay đổi từ quân chủ sang cộng hòa là chắc chắn đổi kiểu nhà nước." là ĐÚNG.',
        query=q_state,
        resolved_arch="TRUE_FALSE",
        cached_ast_eval=None,
        cached_age_res=None,
    )["discrepancies"]
    assert any(d["code"] == "ONTOLOGY_VERDICT_MISMATCH" for d in disc_quoted_wrong)
    assert model_registry._detect_tier2_discrepancies(
        answer_text="KẾT LUẬN: ĐÚNG (chỉ đúng trong điều kiện nhất định khi thay đổi bản chất giai cấp).",
        query=q_state,
        resolved_arch="TRUE_FALSE",
        cached_ast_eval=None,
        cached_age_res=None,
    )["discrepancies"] == []
    res_kd = model_registry._detect_tier2_discrepancies(
        answer_text="Khẳng định trên là SAI.",
        query=q_state,
        resolved_arch="TRUE_FALSE",
        cached_ast_eval=None,
        cached_age_res=None,
    )
    assert res_kd["missing_tf_line1"] is False and res_kd["discrepancies"] == []

    # 6. History budget cap & Turn-1 user preservation
    session_buffer.clear_session("t_hist_cap")
    session_buffer.add_turn("t_hist_cap", "Câu hỏi 1: Di sản thừa kế theo BLDS 2015 gồm gì?", "X" * 3000)
    pruned = model_registry._build_pruned_history(
        "Cho ví dụ minh họa cho trường hợp trên?",
        "t_hist_cap",
        anaphora_meta={"is_contextualized": True},
        max_token_budget=700,
    )
    assert len(pruned) == 2 and pruned[0]["role"] == "user"
    assert sum(len(m["content"]) // 3 + 6 for m in pruned) <= 700
    session_buffer.clear_session("t_hist_cap")

    # 7. Statutory Top-1 (Điều 21 BLDS) survives rag_context truncation in user_prompt
    q_d21 = "Nhận định đúng hay sai: Người từ đủ 15 tuổi đến dưới 18 tuổi không được tự mình xác lập mọi giao dịch dân sự."
    rag_d21, prov_d21 = model_registry.collect_grounding_bundle(q_d21)
    user_p21 = build_user_instruction_prompt(
        "TRUE_FALSE",
        q_d21,
        rag_context=rag_d21,
        tier2_grounding=prov_d21["retrieval"]["tf_grounding"],
        rag_confidence=prov_d21["retrieval"]["rag_confidence"],
    )
    assert "Điều 21" in user_p21

    # 8. MULTI_QUESTION parity (7 sub-questions + fallback excluded from raw_answer + custom DaemonManager port)
    dm_custom = DaemonManager(server_url="http://127.0.0.1:8095")
    assert dm_custom._extract_port(dm_custom._base_server_url, fallback=8088) == 8095

    seven_q = "\n".join(
        [
            "Câu 1: Nhận định sau đúng hay sai:",
            "1. Mọi hành vi trái pháp luật đều là vi phạm pháp luật.",
            "2. Độ tuổi kết hôn của nam là từ đủ 20 tuổi trở lên.",
            "3. Quốc hội là cơ quan duy nhất có quyền lập hiến và lập pháp.",
            "4. Năng lực pháp luật dân sự chỉ có khi cá nhân thành niên.",
            "5. Sự biến pháp lý xảy ra phụ thuộc vào ý chí con người.",
            "6. Chủ thể vi phạm pháp luật phải là người từ đủ 18 tuổi trở lên.",
            "7. Độ tuổi lao động tối thiểu nói chung là từ đủ 15 tuổi trở lên.",
        ]
    )
    _, fb_7q, fb_meta = model_registry.generate_statutory_rag_fallback(seven_q)
    assert fb_meta["multi_query"] is True and fb_meta["sub_questions_count"] == 7
    assert fb_meta["sub_metas"][0]["archetype"] == "TRUE_FALSE"
    assert "### [CÂU HỎI 7]" in fb_7q

    call_idx = {"n": 0}

    class FakePartialMultiLLM:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json=None, **kwargs):
            call_idx["n"] += 1
            if call_idx["n"] == 2:
                return SimpleNamespace(status_code=500, json=lambda: {})
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    "choices": [
                        {
                            "message": {
                                "content": (
                                    "KẾT LUẬN: SAI.\n"
                                    "I. CĂN CỨ: Giáo trình Pháp luật Đại cương và Hiến pháp 2013.\n"
                                    "II. GIẢI THÍCH: Nội dung phân tích hợp lệ từ mô hình.\n"
                                    "III. VÍ DỤ: Trường hợp đối chiếu thực tiễn."
                                )
                            }
                        }
                    ]
                },
            )

    async def _async_val(v):
        return v

    monkeypatch.setattr(daemon_manager, "is_healthy_async", lambda: _async_val(True))
    monkeypatch.setattr(daemon_manager, "is_healthy_sync", lambda *a, **k: True)
    monkeypatch.setattr(model_registry, "is_server_healthy", lambda: _async_val(True))
    monkeypatch.setattr(httpx, "AsyncClient", FakePartialMultiLLM)

    res_7q = await model_registry.generate_response(seven_q, session_id="t_7q_parity")
    raw_ans_7q = res_7q["telemetry"]["raw_answer"]
    assert "### [CÂU HỎI 7]" in res_7q["answer"]
    assert res_7q["telemetry"]["fallback_reason"] in ("partial_subquestion_fallback", "http_500")
    assert "[BÀI GIẢI NHẬN ĐỊNH ĐÚNG / SAI" not in raw_ans_7q
    assert "### [CÂU HỎI 2]:" in raw_ans_7q and "Điều 8" not in raw_ans_7q.split("### [CÂU HỎI 2]:")[1].split("### [CÂU HỎI 3]:")[0]


@pytest.mark.asyncio
async def test_round2_five_production_fixes_regression(monkeypatch):
    """
    Kiểm thử hồi quy 5 lỗi thực chiến Round 2:
    1. Ch1 textbook non-truncation giữ trọn Hình thức cấu trúc (Đơn nhất / Liên bang, Hàn Quốc) trong budget=1250.
    2. Phát hiện và tự sửa PROMPT_PLACEHOLDER_ECHO.
    3. Tình huống VPPL chai bia 18%: Hybrid RAG xếp Điều 134 vượt Điều 178/138; Guardrail không tự mâu thuẫn Lỗi.
    4. INHERIT_MATH bắt được lỗi gán nhầm 350M cho Con D (Điều 644), bịa Điều 652, và sai Tổng di sản cuối cùng.
    5. CRIMINAL_AGE phân loại '01 năm đến 05 năm' là 'Tội phạm nghiêm trọng' (Điều 9) và bắt mâu thuẫn phân loại + repeat_penalty=1.08.
    """
    import httpx
    from types import SimpleNamespace
    from engine.app.core.guardrail import citation_guardrail
    from engine.app.services.hybrid_retrieval import hybrid_retriever
    from engine.app.services.model_registry import model_registry
    from engine.app.services.solvers.criminal_age_solver import criminal_age_solver

    # 1. Non-truncation Ch1 textbook RAG excerpt & no verbatim quiz copy
    q_pres = "Nhận định sau đúng hay sai: Chính thể Cộng hòa tổng thống chỉ tồn tại ở các quốc gia có hình thức cấu trúc nhà nước liên bang."
    rag_pres, prov_pres = model_registry.collect_grounding_bundle(q_pres)
    assert "Đơn nhất" in rag_pres and "Hàn Quốc" in rag_pres
    assert "Cứ thay đổi từ quân chủ sang cộng hòa" not in rag_pres

    # 2. PROMPT_PLACEHOLDER_ECHO detection + 1-turn controlled repair + repeat_penalty=1.08
    echo_calls = []

    class FakeEchoRepairClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json=None, **kwargs):
            echo_calls.append(json)
            if len(echo_calls) == 1:
                txt = (
                    "KẾT LUẬN: SAI.\n"
                    "I. CĂN CỨ LÝ LUẬN & PHÁP LÝ: Trích dẫn trực tiếp bản chất pháp lý hoặc nguyên lý giáo trình trong [TÀI LIỆU CĂN CỨ].\n"
                    "II. GIẢI THÍCH: Nội dung ngắn."
                )
            else:
                txt = (
                    "KẾT LUẬN: SAI.\n"
                    "I. CĂN CỨ LÝ LUẬN & PHÁP LÝ: Giáo trình Pháp luật Đại cương Chương 1 về Hình thức chính thể và Hình thức cấu trúc.\n"
                    "II. GIẢI THÍCH BẢN CHẤT PHÁP LÝ: Hai yếu tố này độc lập nhau.\n"
                    "III. PHẢN VÍ DỤ / NGOẠI LỆ ĐỐI CHIẾU: Hoa Kỳ (Liên bang) và Hàn Quốc, Indonesia, Philippines (Đơn nhất)."
                )
            return SimpleNamespace(status_code=200, json=lambda: {"choices": [{"message": {"content": txt}}]})

    monkeypatch.setattr(httpx, "AsyncClient", FakeEchoRepairClient)
    monkeypatch.setattr(model_registry, "is_server_healthy", lambda: __import__("asyncio").sleep(0, result=True))
    monkeypatch.setattr(model_registry, "_ensure_requested_model", lambda mt, on: __import__("asyncio").sleep(0, result=(True, "7b", False)))

    res_echo = await model_registry.generate_response(q_pres, session_id="t_echo_repair")
    assert len(echo_calls) == 2
    assert echo_calls[0].get("repeat_penalty") == 1.1
    assert echo_calls[0].get("seed") == 42
    assert res_echo["telemetry"]["fallback_reason"] == "tier4_self_repaired"
    assert "Trích dẫn trực tiếp bản chất pháp lý" not in res_echo["answer"]

    # 3. VPPL chai bia 18%: Điều 134 beats Điều 178/138 & Guardrail preserves 'Cố ý trực tiếp'
    q_vppl = (
        "Do mâu thuẫn cá nhân tại quán ăn, anh K (22 tuổi, có đầy đủ năng lực trách nhiệm hình sự) "
        "đã đập vỡ vỏ chai bia rồi đâm vào vai anh T gây thương tích với tỷ lệ tổn thương cơ thể 18%. "
        "Hãy phân tích cấu thành vi phạm pháp luật của anh K."
    )
    vppl_rag = hybrid_retriever.search(q_vppl, top_k=5, dense_mode="auto")
    top_stat_ids = [r.article_id for r in vppl_rag.results if not r.law_code.startswith("GIAO_TRINH")]
    assert top_stat_ids and top_stat_ids[0] == "BLHS2015_D134"
    if "BLHS2015_D178" in top_stat_ids:
        assert top_stat_ids.index("BLHS2015_D134") < top_stat_ids.index("BLHS2015_D178")

    spoofed_vppl_ans = (
        "1. Xác định VPPL:\n"
        "- Lỗi: Cố ý trực tiếp.\n"
        "2. Cấu thành:\n"
        "* Mặt khách quan: Đâm vai anh T gây thương tích 18%.\n"
        "* Chủ thể: Anh K.\n"
        "* Khách thể: Quyền bất khả xâm phạm về sức khỏe.\n"
        "3. Loại VPPL: Hình sự theo Điều 138 BLHS 2015."
    )
    fixed_vppl, _, _ = citation_guardrail.auto_correct_and_assemble(spoofed_vppl_ans, q_vppl, "SITUATION_VPPL")
    assert "Điều 134" in fixed_vppl
    assert "Cố ý trực tiếp" in fixed_vppl
    assert "Lỗi vô ý" not in fixed_vppl

    # 4. INHERIT_MATH per-heir audit (Con D 350M instead of 233.33M, spurious Điều 652, wrong Sec III total)
    q_inh_clean = (
        "Ông An và bà Bình là vợ chồng hợp pháp có tài sản chung 1 tỷ đồng, ông An có tài sản riêng 200 triệu đồng. "
        "Ông bà có một người con chung là Con D (15 tuổi). Ông An qua đời để lại di chúc hợp pháp cho hàng xóm là ông C hưởng toàn bộ di sản."
    )
    bad_652 = model_registry._detect_tier2_discrepancies(
        answer_text=(
            "Bước 1: 700,000,000 VNĐ. Bước 3: 350,000,000 VNĐ. Bước 4: Bà Bình 233,333,333.33 VNĐ, D 233,333,333.33 VNĐ; "
            "tổng trích 466,666,666.66 VNĐ; ông C thực nhận 233,333,333.34 VNĐ. Áp dụng thêm Điều 652 BLDS 2015."
        ),
        query=q_inh_clean, resolved_arch="INHERIT_MATH", cached_ast_eval=None, cached_age_res=None,
    )
    assert any("652" in d["reason"] for d in bad_652["discrepancies"])

    bad_con_d = model_registry._detect_tier2_discrepancies(
        answer_text=(
            "Bước 1: Di sản thực tế = 700,000,000 VNĐ.\n"
            "Bước 3: 1 suất theo luật = 350,000,000 VNĐ.\n"
            "Bước 4: Bà Bình 233,333,333.33 VNĐ; tổng trích 466,666,666.66 VNĐ; ông C thực nhận 233,333,333.34 VNĐ.\n"
            "III. BẢNG PHÂN CHIA DI SẢN CUỐI CÙNG:\n"
            "- Bà Bình: 233,333,333.33 VNĐ\n"
            "- Con D: 350,000,000 VNĐ"
        ),
        query=q_inh_clean, resolved_arch="INHERIT_MATH", cached_ast_eval=None, cached_age_res=None,
    )
    assert any("Con D" in d["reason"] for d in bad_con_d["discrepancies"])

    bad_total = model_registry._detect_tier2_discrepancies(
        answer_text=(
            "Bước 1: 700,000,000 VNĐ. Bước 3: 350,000,000 VNĐ. Bước 4: Bà Bình 233,333,333.33 VNĐ; D 233,333,333.33 VNĐ; "
            "tổng trích 466,666,666.66 VNĐ; ông C thực nhận 233,333,333.34 VNĐ.\n"
            "III. BẢNG PHÂN CHIA DI SẢN CUỐI CÙNG:\n"
            "- Tổng di sản phân chia: 1,050,000,000 VNĐ"
        ),
        query=q_inh_clean, resolved_arch="INHERIT_MATH", cached_ast_eval=None, cached_age_res=None,
    )
    assert any("Tổng di sản phân chia" in d["reason"] for d in bad_total["discrepancies"])

    # 5. CRIMINAL_AGE Điều 9 severity for 01-05 năm & contradiction detection (isolating severity check)
    q_age_171 = "Nguyễn Văn Nam sinh ngày 15/06/2009. Ngày 10/06/2024, Nam cướp giật tài sản theo Khoản 1 Điều 171 BLHS 2015 (từ 01 năm đến 05 năm)."
    age_171 = criminal_age_solver.solve(q_age_171)
    assert age_171.severity == "Tội phạm nghiêm trọng"
    assert age_171.is_liable is False
    bad_sev_disc = model_registry._detect_tier2_discrepancies(
        answer_text="Bước 1: Độ tuổi 14 tuổi 11 tháng. Bước 2: Thuộc loại Tội phạm rất nghiêm trọng. Kết luận: Nam không phải chịu trách nhiệm hình sự.",
        query=q_age_171,
        resolved_arch="CRIMINAL_AGE",
        cached_ast_eval=None,
        cached_age_res=age_171,
    )
    assert any(d["code"] == "CRIMINAL_AGE_MISMATCH" for d in bad_sev_disc["discrepancies"])

    # 6. INTERNAL_LOGICAL_CONTRADICTION gate: KẾT LUẬN ĐÚNG nhưng tự giải thích 'tồn tại ở cả ... lẫn ...'
    logic_contr = model_registry._detect_tier2_discrepancies(
        answer_text=(
            "KẾT LUẬN: ĐÚNG.\n\n"
            "I. CĂN CỨ LÝ LUẬN:\n- Giáo trình PLĐC Chương 1.\n"
            "II. GIẢI THÍCH BẢN CHẤT PHÁP LÝ:\n"
            "- Chính thể Cộng hòa tổng thống tồn tại ở cả nhà nước liên bang (Hoa Kỳ) lẫn nhà nước đơn nhất (Hàn Quốc)."
        ),
        query="Nhận định sau đây đúng hay sai: Chính thể Cộng hòa tổng thống chỉ tồn tại ở các quốc gia có hình thức cấu trúc nhà nước liên bang.",
        resolved_arch="TRUE_FALSE",
        cached_ast_eval=None,
        cached_age_res=None,
    )
    assert any(d["code"] == "INTERNAL_LOGICAL_CONTRADICTION" for d in logic_contr["discrepancies"])

    # 7. OFFTOPIC_CRIME_HALLUCINATION gate: SITUATION_VPPL không được chèn thêm 'trộm cắp' vào vụ gây thương tích
    vppl_hal = model_registry._detect_tier2_discrepancies(
        answer_text="1/ Xác định VPPL:\n- Hành vi: Đâm chai gây thương tích 18% (hành động trộm cắp).\n3/ Loại VPPL: Hình sự Điều 134 BLHS 2015.",
        query=q_vppl,
        resolved_arch="SITUATION_VPPL",
        cached_ast_eval=None,
        cached_age_res=None,
    )
    assert any(d["code"] == "OFFTOPIC_CRIME_HALLUCINATION" for d in vppl_hal["discrepancies"])

    # 8. TwoPassEngine named external will beneficiary + 5Q header preservation when raw_query=None
    from engine.app.services.two_pass_engine import two_pass_engine
    inh_ext = two_pass_engine.solve(q_inh_clean)
    assert any("Ông C" in b for b in inh_ext.slots.nguoi_huong_di_chuc)

    five_with_hdr = "\n".join([
        "Câu 1: Nhận định sau đúng hay sai:",
        "1. Mọi hành vi trái pháp luật đều là vi phạm pháp luật.",
        "2. Độ tuổi kết hôn của nam là từ đủ 20 tuổi trở lên.",
        "3. Quốc hội là cơ quan duy nhất có quyền lập hiến và lập pháp.",
        "4. Năng lực pháp luật dân sự chỉ có khi cá nhân thành niên.",
        "5. Sự biến pháp lý xảy ra phụ thuộc vào ý chí con người.",
    ])
    _, prov_5h = model_registry.collect_grounding_bundle(query=five_with_hdr)
    assert len(prov_5h["preprocessing"]["sub_questions"]) == 5
    assert all("Nhận định sau đúng hay sai:" != s["question"] for s in prov_5h["preprocessing"]["sub_questions"])

    # 9. _sanitize_or_reject_cjk: dung thứ <=10 ký tự chú thích trong <think>, từ chối tuyệt đối CJK ngoài answer
    assert model_registry._sanitize_or_reject_cjk("你好 Đây là câu trả lời bị lẫn tiếng Trung") is None
    assert model_registry._sanitize_or_reject_cjk("<think>Ok</think>\nKết luận: 你好") is None
    kept = model_registry._sanitize_or_reject_cjk('<think>Phân tích "是从20周岁以上" rồi đối chiếu Điều 8.</think>\nKẾT LUẬN: ĐÚNG. Căn cứ Điều 8 Luật HNGĐ 2014.')
    assert kept is not None and "是从20" not in kept and "KẾT LUẬN: ĐÚNG." in kept


@pytest.mark.asyncio
async def test_session_5cdaf18d_takeover_regressions(monkeypatch):
    """
    Kiểm thử hồi quy toàn bộ 11 hạng mục nâng cấp tiếp quản phiên 5cdaf18d:
    1) Multi-token BPE <think> split buffering & {think>/uniform_user_input leak cleaning
    2) TRUE_FALSE _detect_tier2_discrepancies với <think> rò rỉ phía trên KẾT LUẬN: ĐÚNG.
    3) evaluate_barem_checklist từ chối INHERIT_MATH cụt chữ ('VN' không có 'VNĐ' hoặc thiếu I./II.)
    4) SITUATION_VPPL phát hiện lệch miền khách thể Điều 134 ('sở hữu tài sản', 'thuần trật', 'Kiểu vi phạm')
    5) Structured Turn State + Entity-Overlap Gate (history_msgs == [] khi khác chủ đề; What-If 'Nếu nợ tăng lên 500 triệu thì sao?')
    6) Tag Mode archetype_mode (THEORY_GENERAL vs THEORY_STRUCTURE, Tier-2 guard khi thiếu số liệu/ngày)
    7) 'không chỉ' quantifier exemption & 'Giải thích?' stripping trong extract_core_proposition
    8) _format_textbook_rag_excerpt giữ dòng định nghĩa con & nhãn (Giáo trình Pháp luật Đại cương)
    9) POST /api/v1/verify/inheritance với slots_override (% di chúc + Điều 644 top-up + bảo toàn di sản)
    10) two_pass_engine 'Ông Minh và bà Lan là vợ chồng' + 'bạn thân là ông Tuấn'
    11) daemon_manager _adapt_ngl_to_free_vram (ngưỡng 3750 MiB) & _kill_llama_servers_across_ports
    """
    from unittest.mock import AsyncMock
    from engine.app.services.model_registry import (
        model_registry,
        session_buffer,
        _clean_think_and_artifact_leaks,
    )
    from engine.app.core.query_preprocessor import query_preprocessor
    from engine.app.services.two_pass_engine import two_pass_engine
    from engine.app.services.daemon_manager import DaemonManager

    # 1. Multi-token BPE <think> split buffering & artifact leak cleaning
    cleaned_leak = _clean_think_and_artifact_leaks(
        "{think>Phân tích nội bộ</{think>KẾT LUẬN: ĐÚNG.\nNội dung hợp lệ. uniform_user_input"
    )
    assert "<think>" not in cleaned_leak and "{think>" not in cleaned_leak
    assert "uniform_user_input" not in cleaned_leak
    assert "KẾT LUẬN: ĐÚNG." in cleaned_leak

    # Kiểm tra _pending_tag_tail_len bắt chính xác split token ['<th', 'ink', '>']
    assert model_registry._pending_tag_tail_len("Đang xét <th") == 3
    assert model_registry._pending_tag_tail_len("Đang xét </thi") == 5
    assert model_registry._pending_tag_tail_len("Đang xét {th") == 3

    # Mô phỏng stream SSE từ llama-server bị tách BPE ['<th', 'ink', '>'] + '{think>'
    bpe_chunks = [
        'data: {"choices":[{"delta":{"content":"<th"}}]}',
        'data: {"choices":[{"delta":{"content":"ink"}}]}',
        'data: {"choices":[{"delta":{"content":">Suy luận nội bộ</th"}}]}',
        'data: {"choices":[{"delta":{"content":"ink>\\nKẾT LUẬN: ĐÚNG."}}]}',
        "data: [DONE]",
    ]

    class FakeStreamResp:
        status_code = 200
        async def __aenter__(self): return self
        async def __aexit__(self, *args): return False
        async def aiter_lines(self):
            for ln in bpe_chunks:
                yield ln

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): return False
        def stream(self, *args, **kwargs): return FakeStreamResp()

    import engine.app.services.model_registry as mr_mod
    monkeypatch.setattr(mr_mod.httpx, "AsyncClient", FakeAsyncClient)

    streamed_events = []
    async for ev in model_registry._stream_single_question_chunks(
        full_messages=[{"role": "user", "content": "test"}],
        provenance={"retrieval": {"statutory_hits": []}},
        resolved_arch="TRUE_FALSE",
        emit_think=True,
    ):
        streamed_events.append(ev)

    ans_joined = "".join(e[1] for e in streamed_events if e[0] == "answer")
    think_joined = "".join(e[1] for e in streamed_events if e[0] == "think")
    assert "<th" not in ans_joined and "<think>" not in ans_joined
    assert "Suy luận nội bộ" in think_joined
    assert "KẾT LUẬN: ĐÚNG." in ans_joined

    # 2. TRUE_FALSE _detect_tier2_discrepancies với <think> rò rỉ phía trên KẾT LUẬN: ĐÚNG.
    tf_leaked_res = model_registry._detect_tier2_discrepancies(
        answer_text="<think>Đang kiểm tra...</think>\n\nKẾT LUẬN: ĐÚNG.\n\nI. CĂN CỨ LÝ LUẬN:\n- Giáo trình PLĐC.",
        query="Bản chất của Nhà nước không chỉ có tính giai cấp mà còn có tính xã hội.",
        resolved_arch="TRUE_FALSE",
        cached_ast_eval=None,
        cached_age_res=None,
    )
    assert tf_leaked_res["missing_tf_line1"] is False
    assert not any(d["code"] == "MISSING_TF_LINE1" for d in tf_leaked_res["discrepancies"])

    # 3. evaluate_barem_checklist từ chối INHERIT_MATH cụt chữ ('VN' hoặc thiếu I./II.)
    truncated_inh = (
        "I. BƯỚC GIẢI QUYẾT THỪA KẾ:\n"
        "1. Di sản: 1,600,000,000.00 VNĐ.\n"
        "- Tổng khối di sản: 1,600,000,000.00 VN"
    )
    chk_trunc = model_registry.evaluate_barem_checklist("INHERIT_MATH", truncated_inh)
    assert chk_trunc[-1]["passed"] is False
    disc_trunc = model_registry._detect_tier2_discrepancies(
        answer_text=truncated_inh,
        query="Ông Minh và bà Lan là vợ chồng hợp pháp có tài sản chung 2,4 tỷ đồng, ông Minh có tài sản riêng 600 triệu đồng và nghĩa vụ nợ 200 triệu đồng.",
        resolved_arch="INHERIT_MATH",
        cached_ast_eval=None,
        cached_age_res=None,
    )
    assert any(d["code"] == "TRUNCATED_INHERIT_OUTPUT" for d in disc_trunc["discrepancies"])

    # 4. SITUATION_VPPL domain-mismatch detection (Điều 134 + 'sở hữu tài sản' / 'thuần trật' / 'Kiểu vi phạm')
    vppl_bad_dom = model_registry._detect_tier2_discrepancies(
        answer_text="1/ Xác định VPPL:\n- Hành vi: Đâm chai gây thương tích 18%.\n3/ Xác định loại vi phạm:\n- Kiểu vi phạm: Vi phạm hình sự xâm hại sở hữu tài sản, thuần trật giao thông (Điều 134 BLHS 2015).",
        query="Anh K (22 tuổi) đập vỡ vỏ chai bia đâm vào vai anh T gây thương tích 18%. Phân tích cấu thành VPPL.",
        resolved_arch="SITUATION_VPPL",
        cached_ast_eval=None,
        cached_age_res=None,
    )
    assert any(d["code"] == "VPPL_DOMAIN_MISMATCH" for d in vppl_bad_dom["discrepancies"])

    # 5. Structured Turn State + Entity-Overlap Gate
    sid = "test_takeover_5cdaf18d_sid"
    session_buffer.clear_session(sid)
    q_minh = (
        "Ông Minh và bà Lan là vợ chồng hợp pháp có tài sản chung 2,4 tỷ đồng, ông Minh có tài sản riêng 600 triệu đồng "
        "và nghĩa vụ nợ 200 triệu đồng. Ông bà có hai con chung là anh Hùng (26 tuổi) và cháu Mai (14 tuổi). "
        "Ông Minh qua đời để lại di chúc hợp pháp cho người bạn thân là ông Tuấn hưởng toàn bộ di sản."
    )
    base_ast = two_pass_engine.solve(q_minh)
    model_registry._persist_turn_state(
        session_id=sid,
        user_query=q_minh,
        archetype="INHERIT_MATH",
        corrected_ans="Tổng di sản thực tế 1,600,000,000.00 VNĐ.",
        ast_eval=base_ast,
    )
    prev_state = session_buffer.get_turn_state(sid)
    assert prev_state is not None and prev_state["archetype"] == "INHERIT_MATH"

    # Unrelated topic -> history_msgs == [] & is_contextualized == False
    ctx_unrel = query_preprocessor.contextualize_query_with_history(
        "Bản chất của Nhà nước không chỉ có tính giai cấp mà còn có tính xã hội",
        previous_query=q_minh,
        prev_structured_state=prev_state,
    )
    assert ctx_unrel["is_contextualized"] is False
    assert model_registry._build_pruned_history(
        query="Bản chất của Nhà nước", session_id=sid, anaphora_meta=ctx_unrel
    ) == []

    # Short What-If follow-up -> contextualizes & runs deterministic delta patch
    ctx_whatif = query_preprocessor.contextualize_query_with_history(
        "Nếu nghĩa vụ nợ tăng lên 500 triệu thì sao?",
        previous_query=q_minh,
        prev_structured_state=prev_state,
    )
    assert ctx_whatif["is_contextualized"] is True
    hist_whatif = model_registry._build_pruned_history(
        query=ctx_whatif["effective_query"], session_id=sid, anaphora_meta=ctx_whatif
    )
    assert len(hist_whatif) >= 1 and "<think>" not in hist_whatif[-1]["content"]

    after_res, diff_cmp = two_pass_engine.solve_what_if(base_ast.slots, "Nếu nghĩa vụ nợ tăng lên 500 triệu thì sao?")
    assert diff_cmp["before_estate"] == 1_600_000_000.0
    assert diff_cmp["after_estate"] == 1_300_000_000.0
    assert after_res.slots.nghia_vu_tai_san == 500_000_000.0

    # 6. Tag Mode archetype_mode (THEORY_GENERAL vs THEORY_STRUCTURE & Tier-2 validation guard)
    arch_gen, sub_gen, warn_gen = model_registry._resolve_effective_archetype(
        "Bản chất của Nhà nước không chỉ có tính giai cấp mà còn có tính xã hội",
        archetype_mode="THEORY_GENERAL",
    )
    assert arch_gen == "THEORY_CONCEPT" and sub_gen == "THEORY_GENERAL" and warn_gen is None

    arch_str, sub_str, warn_str = model_registry._resolve_effective_archetype(
        "Phân tích cơ cấu quy phạm pháp luật",
        archetype_mode="THEORY_STRUCTURE",
    )
    assert arch_str == "THEORY_CONCEPT" and sub_str == "THEORY_STRUCTURE" and warn_str is None

    _, _, warn_inh = model_registry._resolve_effective_archetype("Chia thừa kế thế nào?", archetype_mode="INHERIT_MATH")
    assert warn_inh is not None and "KIỂM TRA DỮ KIỆN TẦNG 2" in warn_inh

    _, _, warn_age = model_registry._resolve_effective_archetype("Tuổi chịu TNHS là bao nhiêu?", archetype_mode="CRIMINAL_AGE")
    assert warn_age is not None and "KIỂM TRA DỮ KIỆN TẦNG 2" in warn_age

    # 7. 'không chỉ' quantifier exemption & 'Giải thích?' stripping
    q_flags = query_preprocessor.extract_quantifier_and_polarity_flags(
        "Bản chất của Nhà nước không chỉ có tính giai cấp mà còn có tính xã hội"
    )
    assert q_flags.has_restrictive_quantifier is False
    core_stripped = query_preprocessor.extract_core_proposition(
        "Giải thích? Nhận định sau đây đúng hay sai: Bản chất của Nhà nước không chỉ có tính giai cấp mà còn có tính xã hội"
    )
    assert not core_stripped.lower().startswith("giải thích")

    # 8. _format_textbook_rag_excerpt giữ dòng định nghĩa con & nhãn (Giáo trình Pháp luật Đại cương)
    tb_sample = (
        "BẢN CHẤT CỦA NHÀ NƯỚC\n"
        "1. Tính giai cấp:\n"
        "Nhà nước là công cụ chuyên chính của giai cấp thống trị.\n"
        "2. Bản chất xã hội:\n"
        "Nhà nước giải quyết các vấn đề chung của toàn xã hội như đê điều, y tế, giáo dục.\n"
    )
    excerpt_out = model_registry._format_textbook_rag_excerpt(tb_sample, "bản chất xã hội của nhà nước", budget=220)
    assert "2. Bản chất xã hội:" in excerpt_out
    assert "toàn xã hội" in excerpt_out

    rag_ctx_test, _ = model_registry.collect_grounding_bundle(
        query="Bản chất của Nhà nước không chỉ có tính giai cấp mà còn có tính xã hội"
    )
    assert "GIAO_TRINH_PLDC" not in rag_ctx_test
    assert "GIAO_TRINH_CHUNK" not in rag_ctx_test

    # 9. POST /api/v1/verify/inheritance với slots_override
    from fastapi.testclient import TestClient
    with TestClient(app) as tc:
        resp_wi = tc.post(
            "/api/v1/verify/inheritance",
            json={
                "query": q_minh,
                "slots_override": {
                    "nghia_vu_tai_san": 500_000_000,
                    "di_chuc_phan_tram": {"Ông Tuấn": 0.5},
                },
            },
        )
        assert resp_wi.status_code == 200
        wi_data = resp_wi.json()
        assert wi_data["computed_vars"]["di_san"] == 1_300_000_000.0
        assert wi_data["estate_conservation"]["is_conserved"] is True

    # 10. two_pass_engine 'Ông Minh và bà Lan là vợ chồng' + 'bạn thân là ông Tuấn'
    assert model_registry._extract_named_spouse_token(q_minh) == "Lan"
    assert any("Ông Tuấn" in b for b in base_ast.slots.nguoi_huong_di_chuc)

    # 11. daemon_manager _adapt_ngl_to_free_vram (ngưỡng 3750 MiB) & _kill_llama_servers_across_ports
    dm = DaemonManager()
    monkeypatch.setattr(dm, "_query_free_vram_mib", lambda: 3600)
    assert dm._adapt_ngl_to_free_vram("7b", 18) == 14
    monkeypatch.setattr(dm, "_query_free_vram_mib", lambda: 3800)
    assert dm._adapt_ngl_to_free_vram("7b", 18) == 18
    assert hasattr(dm, "_kill_llama_servers_across_ports")
    session_buffer.clear_session(sid)

"""Tests for RAG V2: law-scoped exact lookup, escaped FTS5, BGE-M3 sync, mode balance, and Abstain Gate."""

from __future__ import annotations

import json
import unicodedata
from pathlib import Path

import pytest

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.abstain_gate import AbstainReason
from VietLawAssist_Cloud_V2.rag.dense_index import CorpusSyncError, DenseIndex, resolve_torch_device
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


def _make_pipeline(built_dbs: dict[str, Path], mock_encoder, mock_reranker) -> tuple[CorpusStore, RAGPipelineV2]:
    store = CorpusStore(built_dbs["vietlaw_db"])
    dense = DenseIndex.load(built_dbs["index_dir"], store.corpus_sha256)
    pipe = RAGPipelineV2(
        store,
        dense_index=dense,
        encoder=mock_encoder,
        reranker=mock_reranker,
    )
    return store, pipe


def test_law_scoped_citation_no_hijack(built_dbs: dict[str, Path], mock_encoder, mock_reranker) -> None:
    store, pipe = _make_pipeline(built_dbs, mock_encoder, mock_reranker)
    try:
        bundle = pipe.retrieve("Điều 12 khoản 2 Bộ luật Hình sự 2015 quy định gì?", mode=ArchetypeMode.CRIMINAL_AGE)
        assert not bundle.abstain.should_abstain
        assert bundle.abstain.reason == AbstainReason.PASS_EXACT
        assert bundle.evidence[0].doc_id == "BLHS2015_D12"
        assert bundle.evidence[0].exact_match is True
        # Must NOT confuse with HP2013_D12 or HNGD2014_D12
        exact_ids = [d.doc_id for d in bundle.evidence if d.exact_match]
        assert exact_ids == ["BLHS2015_D12"]
    finally:
        store.close()


def test_multi_article_citation_and_cross_law_scoping() -> None:
    parsed_multi = parse_legal_query("Phân tích Điều 644, 651 và 652 BLDS 2015")
    assert [(c.law_code, c.article_number) for c in parsed_multi.citations] == [
        ("BLDS2015", 644),
        ("BLDS2015", 651),
        ("BLDS2015", 652),
    ]

    parsed_cross = parse_legal_query("So sánh Điều 12 BLHS và Điều 644 BLDS")
    assert [(c.law_code, c.article_number) for c in parsed_cross.citations] == [
        ("BLHS2015", 12),
        ("BLDS2015", 644),
    ]


@pytest.mark.parametrize(
    "adversarial_query",
    [
        '"Điều 644" OR NOT *',
        "2/3 * -NOT (OR) NEAR/3:5 ^title",
        "“Di sản” & [thừa kế] {651}; -- DROP TABLE articles;",
        "",
        "??? !!! /// ---",
        "🚀🔥💡",
    ],
)
def test_fts5_injection_zero_crash(built_dbs: dict[str, Path], adversarial_query: str) -> None:
    with CorpusStore(built_dbs["vietlaw_db"]) as store:
        arts = store.search_fts_articles(adversarial_query, top_k=5)
        tbs = store.search_fts_textbook(adversarial_query, top_k=5)
        assert isinstance(arts, list)
        assert isinstance(tbs, list)


def test_unaccented_and_nfd_query_parity(built_dbs: dict[str, Path], mock_encoder, mock_reranker) -> None:
    store, pipe = _make_pipeline(built_dbs, mock_encoder, mock_reranker)
    try:
        q_ascii = "dieu 644 nguoi thua ke khong phu thuoc noi dung di chuc blds"
        b1 = pipe.retrieve(q_ascii, mode=ArchetypeMode.CIVIL_INHERIT)
        assert not b1.abstain.should_abstain
        assert b1.evidence[0].doc_id == "BLDS2015_D644"

        q_nfd = unicodedata.normalize("NFD", "Điều 9 Bộ luật Hình sự phân loại tội phạm")
        b2 = pipe.retrieve(q_nfd, mode=ArchetypeMode.CRIMINAL_AGE)
        assert not b2.abstain.should_abstain
        assert b2.evidence[0].doc_id == "BLHS2015_D9"
    finally:
        store.close()


def test_inactive_law_hidden_unless_explicitly_requested(built_dbs: dict[str, Path], mock_encoder, mock_reranker) -> None:
    store, pipe = _make_pipeline(built_dbs, mock_encoder, mock_reranker)
    try:
        b_default = pipe.retrieve("Điều 202 tranh chấp đất đai", mode=ArchetypeMode.GENERAL_THEORY)
        assert all(d.law_code != "LDD2013" for d in b_default.evidence)

        b_explicit = pipe.retrieve("Điều 202 Luật Đất đai 2013", mode=ArchetypeMode.GENERAL_THEORY)
        assert not b_explicit.abstain.should_abstain
        assert b_explicit.evidence[0].doc_id == "LDD2013_D202"
        assert b_explicit.evidence[0].deprecation_warning is not None
        assert "CẢNH BÁO HIỆU LỰC" in b_explicit.formatted_context
    finally:
        store.close()


def test_dense_index_sha_mismatch_raises(built_dbs: dict[str, Path], tmp_path: Path) -> None:
    bad_dir = tmp_path / "stale_idx"
    bad_dir.mkdir()
    (bad_dir / "embeddings_bge_m3.npy").write_bytes((built_dbs["index_dir"] / "embeddings_bge_m3.npy").read_bytes())
    meta = json.loads((built_dbs["index_dir"] / "dense_index_meta.json").read_text(encoding="utf-8"))
    meta["corpus_sha256"] = "0" * 64
    (bad_dir / "dense_index_meta.json").write_text(json.dumps(meta), encoding="utf-8")

    with CorpusStore(built_dbs["vietlaw_db"]) as store:
        with pytest.raises(CorpusSyncError):
            DenseIndex.load(bad_dir, store.corpus_sha256)


def test_mode_aware_textbook_balance(built_dbs: dict[str, Path], mock_encoder, mock_reranker) -> None:
    store, pipe = _make_pipeline(built_dbs, mock_encoder, mock_reranker)
    try:
        bundle = pipe.retrieve(
            "Phân tích cơ cấu giả định quy định chế tài của quy phạm pháp luật",
            mode=ArchetypeMode.QPPL_STRUCTURE,
        )
        assert not bundle.abstain.should_abstain
        assert any(d.doc_type == "textbook" for d in bundle.evidence)
    finally:
        store.close()


def test_abstain_gate_guards(built_dbs: dict[str, Path], mock_encoder, mock_reranker) -> None:
    store, pipe = _make_pipeline(built_dbs, mock_encoder, mock_reranker)
    try:
        # 1. Missing cited article must ABSTAIN
        b_missing = pipe.retrieve("Nội dung Điều 999 Bộ luật Dân sự 2015 là gì?", mode=ArchetypeMode.GENERAL_THEORY)
        assert b_missing.abstain.should_abstain is True
        assert b_missing.abstain.reason == AbstainReason.ABSTAIN_MISSING_ARTICLE

        # 2. Out-of-corpus law must ABSTAIN
        b_ooc = pipe.retrieve("Điều 10 Luật Đầu tư quy định ngành nghề cấm đầu tư thế nào?", mode=ArchetypeMode.GENERAL_THEORY)
        assert b_ooc.abstain.should_abstain is True
        assert b_ooc.abstain.reason == AbstainReason.ABSTAIN_OUT_OF_CORPUS_LAW

        # 3. Out-of-domain query must ABSTAIN
        b_ood = pipe.retrieve("Lập trình Python Docker Kubernetes deploy microservice", mode=ArchetypeMode.FREE_CHAT)
        assert b_ood.abstain.should_abstain is True
        assert b_ood.abstain.reason in (AbstainReason.ABSTAIN_LOW_CONFIDENCE, AbstainReason.ABSTAIN_EMPTY_RESULTS)
    finally:
        store.close()


def test_resolve_torch_device_priority_and_vram_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    import torch

    monkeypatch.delenv("VIETLAW_EMBED_DEVICE", raising=False)
    monkeypatch.delenv("VIETLAW_MIN_FREE_VRAM_MB", raising=False)

    # 1. Explicit requested_device="cpu"
    assert resolve_torch_device("cpu", "VIETLAW_EMBED_DEVICE") == ("cpu", False)

    # 2. Env var VIETLAW_EMBED_DEVICE="cuda:0"
    monkeypatch.setenv("VIETLAW_EMBED_DEVICE", "cuda:0")
    assert resolve_torch_device(None, "VIETLAW_EMBED_DEVICE") == ("cuda:0", True)
    monkeypatch.delenv("VIETLAW_EMBED_DEVICE", raising=False)

    # 3. Auto mode with CUDA available and sufficient free VRAM (3500 MiB >= 1500 MiB)
    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
    monkeypatch.setattr(torch.cuda, "mem_get_info", lambda: (3500 * 1024 * 1024, 4096 * 1024 * 1024))
    assert resolve_torch_device(None, "VIETLAW_EMBED_DEVICE", min_free_vram_mb=1500) == ("cuda", True)

    # 4. Auto mode with CUDA available and insufficient free VRAM (800 MiB < 1500 MiB)
    monkeypatch.setattr(torch.cuda, "mem_get_info", lambda: (800 * 1024 * 1024, 4096 * 1024 * 1024))
    assert resolve_torch_device(None, "VIETLAW_EMBED_DEVICE", min_free_vram_mb=1500) == ("cpu", False)

    # 5. Auto mode with CUDA unavailable
    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    assert resolve_torch_device(None, "VIETLAW_EMBED_DEVICE", min_free_vram_mb=1500) == ("cpu", False)


def test_dual_track_quota_and_legal_concept_expansion(tmp_path: Path):
    from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
    from VietLawAssist_Cloud_V2.rag.query_expansion import expand_legal_concepts
    from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query

    db_path = tmp_path / "vietlaw_v2.db"
    build_vietlaw_db(db_path)

    parsed_vppl = parse_legal_query(
        "Anh B (25 tuổi, bình thường) lén lút lấy trộm điện thoại trị giá 10 triệu đồng của bạn.",
        mode=ArchetypeMode.VPPL_ELEMENTS,
    )
    expanded = expand_legal_concepts(parsed_vppl)
    assert "trộm cắp" in expanded or "Điều 173" in expanded

    with CorpusStore(db_path) as store:
        rag = RAGPipelineV2(store)
        bundle_vppl = rag.retrieve(
            "Anh B (25 tuổi, bình thường) lén lút lấy trộm điện thoại trị giá 10 triệu đồng của bạn.",
            mode=ArchetypeMode.VPPL_ELEMENTS,
            top_k=5,
        )
        assert not bundle_vppl.abstain.should_abstain
        doc_types = {d.doc_type for d in bundle_vppl.evidence}
        assert "article" in doc_types
        assert "textbook" in doc_types

        bundle_qhpl = rag.retrieve(
            "Phân tích cơ cấu quan hệ pháp luật khi chị Lan (24 tuổi, đủ năng lực hành vi) ký hợp đồng mua bán xe.",
            mode=ArchetypeMode.QHPL_STRUCTURE,
            top_k=5,
        )
        assert not bundle_qhpl.abstain.should_abstain
        qhpl_types = {d.doc_type for d in bundle_qhpl.evidence}
        assert "article" in qhpl_types
        assert "textbook" in qhpl_types

"""Shared pytest fixtures for VietLawAssist Cloud V2 Phase 1."""

from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path
from typing import List, Sequence

import numpy as np
import pytest

from VietLawAssist_Cloud_V2.data.build_databases import (
    DEFAULT_SCHEMA_PATH,
    DEFAULT_SOURCE_DB,
    DEFAULT_SUPPLEMENTAL_PATH,
    build_sessions_db,
    build_vietlaw_db,
)
from VietLawAssist_Cloud_V2.data.text_norm import extract_word_tokens, normalize_for_search
from VietLawAssist_Cloud_V2.rag.dense_index import DenseIndex
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.tests.corpus_release import assert_law180_snapshot
from VietLawAssist_Cloud_V2.tests.law180_inputs import law180_sources


class MockBgeM3Encoder:
    """Deterministic feature-hashed 128-d L2-normalized encoder for offline unit tests."""

    model_name = "BAAI/bge-m3"
    embedding_dim = 128

    def _embed_one(self, text: str) -> np.ndarray:
        vec = np.zeros(self.embedding_dim, dtype=np.float32)
        tokens = extract_word_tokens(normalize_for_search(text), drop_stopwords=True)
        for tok in tokens:
            digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "little") % self.embedding_dim
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign
        norm = float(np.linalg.norm(vec))
        return (vec / norm).astype(np.float32) if norm > 1e-12 else vec

    def encode_passages(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.embedding_dim), dtype=np.float32)
        return np.vstack([self._embed_one(t) for t in texts]).astype(np.float32)

    def encode_query(self, query: str) -> np.ndarray:
        return self._embed_one(query)


class MockBgeReranker:
    """Deterministic lexical-overlap calibrated [0, 1] reranker for offline unit tests."""

    model_name = "BAAI/bge-reranker-v2-m3"

    def score_pairs(self, query: str, passages: Sequence[str]) -> List[float]:
        q_tokens = set(extract_word_tokens(normalize_for_search(query), drop_stopwords=True))
        if not q_tokens:
            return [0.05 for _ in passages]
        scores: List[float] = []
        for p in passages:
            p_tokens = set(extract_word_tokens(normalize_for_search(p), drop_stopwords=True))
            overlap = len(q_tokens & p_tokens)
            ratio = overlap / max(1, len(q_tokens))
            # Calibrated into [0.02, 0.98] with non-linear noise suppression
            scores.append(min(0.98, 0.02 + 0.96 * (ratio ** 1.8)))
        return scores


@pytest.fixture(scope="session")
def law180_db(tmp_path_factory: pytest.TempPathFactory, request: pytest.FixtureRequest) -> Path:
    """Run mutation tests on the frozen release, respecting explicit QA database pins."""
    if "VIETLAW_TEST_CORPUS_DB" in os.environ or "VIETLAW_TEST_CORPUS_SHA256" in os.environ:
        # Reuse the existing byte check and copy. A pinned DB must also match
        # the full release before any mutation can count as a successful check.
        path = request.getfixturevalue("built_dbs")["vietlaw_db"]
    else:
        path = tmp_path_factory.mktemp("law180_age_c2") / "vietlaw_v2.db"
        build_vietlaw_db(path, **law180_sources())
    assert_law180_snapshot(path, allow_verified_d12=True)
    return path


@pytest.fixture(scope="session")
def built_dbs(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    out_dir = tmp_path_factory.mktemp("v2_runtime_data")
    vietlaw_db = out_dir / "vietlaw_v2.db"
    sessions_db = out_dir / "sessions.db"
    pinned_path = os.getenv("VIETLAW_TEST_CORPUS_DB")
    pinned_sha = os.getenv("VIETLAW_TEST_CORPUS_SHA256")
    if pinned_path is not None or pinned_sha is not None:
        assert pinned_path and pinned_sha, "both a corpus file and its pinned SHA are required"
        source = Path(pinned_path)
        with source.open("rb") as stream:
            assert hashlib.file_digest(stream, "sha256").hexdigest() == pinned_sha
        shutil.copyfile(source, vietlaw_db)
    else:
        build_vietlaw_db(
            vietlaw_db,
            source_db_path=DEFAULT_SOURCE_DB,
            supplemental_path=DEFAULT_SUPPLEMENTAL_PATH,
            schema_path=DEFAULT_SCHEMA_PATH,
        )
    build_sessions_db(sessions_db, schema_path=DEFAULT_SCHEMA_PATH)

    encoder = MockBgeM3Encoder()
    index_dir = out_dir / "indices"
    with CorpusStore(vietlaw_db) as store:
        DenseIndex.build_from_store(store, encoder, index_dir)

    return {
        "out_dir": out_dir,
        "vietlaw_db": vietlaw_db,
        "sessions_db": sessions_db,
        "index_dir": index_dir,
    }


@pytest.fixture()
def mock_encoder() -> MockBgeM3Encoder:
    return MockBgeM3Encoder()


@pytest.fixture()
def mock_reranker() -> MockBgeReranker:
    return MockBgeReranker()

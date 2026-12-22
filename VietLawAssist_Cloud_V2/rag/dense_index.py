"""Exact NumPy Dense Index using BAAI/bge-m3 via transformers (no ANN approximation)."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Dict, List, Optional, Protocol, Sequence, Tuple

import numpy as np

from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore

logger = logging.getLogger(__name__)


class CorpusSyncError(RuntimeError):
    """Raised when dense index metadata diverges from vietlaw_v2.db corpus_sha256."""


class DenseEncoder(Protocol):
    """Protocol for dense embedding encoders (real BGE-M3 or deterministic test mocks)."""

    model_name: str
    embedding_dim: int

    def encode_passages(self, texts: Sequence[str]) -> np.ndarray:
        """Encode passages into L2-normalized float32 matrix of shape (N, D)."""

    def encode_query(self, query: str) -> np.ndarray:
        """Encode single query into L2-normalized float32 vector of shape (D,)."""


def _l2_normalize(arr: np.ndarray) -> np.ndarray:
    arr = np.asarray(arr, dtype=np.float32)
    if arr.ndim == 1:
        norm = float(np.linalg.norm(arr))
        return arr / norm if norm > 1e-12 else arr
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    norms = np.where(norms > 1e-12, norms, 1.0)
    return (arr / norms).astype(np.float32)


def resolve_torch_device(
    requested_device: Optional[str],
    env_var: str,
    min_free_vram_mb: int = 1500,
) -> Tuple[str, bool]:
    """Resolve (device, use_fp16) with explicit, env-var, and free-VRAM guard."""
    if requested_device is not None and requested_device.strip():
        device = requested_device.strip()
        return device, device.lower().startswith("cuda")

    env_device = os.getenv(env_var, "").strip()
    if env_device:
        return env_device, env_device.lower().startswith("cuda")

    import torch

    if not torch.cuda.is_available():
        return "cpu", False

    free_bytes, _ = torch.cuda.mem_get_info()
    threshold_mb = int(os.getenv("VIETLAW_MIN_FREE_VRAM_MB", str(min_free_vram_mb)))
    free_mb = free_bytes // (1024 * 1024)
    if free_bytes >= threshold_mb * 1024 * 1024:
        return "cuda", True

    logger.warning(
        "Insufficient free GPU VRAM (%d MiB < %d MiB threshold); falling back to CPU.",
        free_mb,
        threshold_mb,
    )
    return "cpu", False


class BgeM3Encoder:
    """Lazy-loading BAAI/bge-m3 encoder using transformers + torch CLS pooling."""

    def __init__(
        self,
        model_name: str = "BAAI/bge-m3",
        *,
        device: Optional[str] = None,
        max_length: int = 1024,
        batch_size: int = 8,
        use_fp16: Optional[bool] = None,
        min_free_vram_mb: int = 1500,
    ) -> None:
        self.model_name = model_name
        self.embedding_dim = 1024
        self._requested_device = device
        self.max_length = max_length
        self.batch_size = batch_size
        self._requested_fp16 = use_fp16
        self._min_free_vram_mb = min_free_vram_mb
        self._tokenizer = None
        self._model = None
        self._device = None
        self._use_fp16 = False

    def _ensure_loaded(self) -> None:
        if self._model is not None:
            return
        import torch
        from transformers import AutoModel, AutoTokenizer

        self._device, auto_fp16 = resolve_torch_device(
            self._requested_device,
            "VIETLAW_EMBED_DEVICE",
            min_free_vram_mb=self._min_free_vram_mb,
        )
        self._use_fp16 = auto_fp16 if self._requested_fp16 is None else bool(self._requested_fp16)
        target_dtype = (
            torch.float16
            if (self._use_fp16 and self._device.lower().startswith("cuda"))
            else torch.float32
        )
        self._tokenizer = AutoTokenizer.from_pretrained(self.model_name, use_fast=True)
        self._model = AutoModel.from_pretrained(self.model_name, torch_dtype=target_dtype).to(self._device)
        self._model.eval()

    def encode_passages(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.embedding_dim), dtype=np.float32)
        self._ensure_loaded()
        import torch

        chunks: List[np.ndarray] = []
        with torch.inference_mode():
            for start in range(0, len(texts), self.batch_size):
                batch = list(texts[start : start + self.batch_size])
                encoded = self._tokenizer(
                    batch,
                    padding=True,
                    truncation=True,
                    max_length=self.max_length,
                    return_tensors="pt",
                ).to(self._device)
                outputs = self._model(**encoded)
                cls_vecs = outputs.last_hidden_state[:, 0].float()
                cls_vecs = torch.nn.functional.normalize(cls_vecs, p=2, dim=-1)
                chunks.append(cls_vecs.cpu().numpy().astype(np.float32))
        return np.vstack(chunks)

    def encode_query(self, query: str) -> np.ndarray:
        mat = self.encode_passages([query])
        return _l2_normalize(mat[0])


class DenseIndex:
    """Exact NumPy cosine-similarity index strictly bound to corpus_sha256."""

    EMBEDDINGS_FILE = "embeddings_bge_m3.npy"
    META_FILE = "dense_index_meta.json"

    def __init__(
        self,
        *,
        embeddings: np.ndarray,
        doc_ids: List[str],
        doc_types: List[str],
        is_active_mask: List[bool],
        corpus_sha256: str,
        model_name: str,
    ) -> None:
        self._embeddings = _l2_normalize(embeddings)
        self._doc_ids = doc_ids
        self._doc_types = doc_types
        self._is_active_mask = np.asarray(is_active_mask, dtype=bool)
        self.corpus_sha256 = corpus_sha256
        self.model_name = model_name

    @property
    def doc_count(self) -> int:
        return len(self._doc_ids)

    @property
    def embedding_dim(self) -> int:
        return int(self._embeddings.shape[1]) if self._embeddings.ndim == 2 else 0

    @classmethod
    def build_from_store(
        cls,
        store: CorpusStore,
        encoder: DenseEncoder,
        index_dir: Path,
    ) -> "DenseIndex":
        docs = store.get_all_corpus_docs_ordered()
        passages = [d.passage_text() for d in docs]
        embeddings = encoder.encode_passages(passages)
        embeddings = _l2_normalize(embeddings)

        doc_ids = [d.doc_id for d in docs]
        doc_types = [d.doc_type for d in docs]
        is_active_mask = [bool(d.is_active) for d in docs]
        corpus_sha = store.corpus_sha256

        index_dir.mkdir(parents=True, exist_ok=True)
        np.save(index_dir / cls.EMBEDDINGS_FILE, embeddings.astype(np.float32))
        meta: Dict[str, object] = {
            "corpus_sha256": corpus_sha,
            "model_name": encoder.model_name,
            "embedding_dim": int(embeddings.shape[1]) if embeddings.ndim == 2 else encoder.embedding_dim,
            "doc_count": len(doc_ids),
            "doc_ids": doc_ids,
            "doc_types": doc_types,
            "is_active_mask": is_active_mask,
        }
        (index_dir / cls.META_FILE).write_text(
            json.dumps(meta, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return cls(
            embeddings=embeddings,
            doc_ids=doc_ids,
            doc_types=doc_types,
            is_active_mask=is_active_mask,
            corpus_sha256=corpus_sha,
            model_name=encoder.model_name,
        )

    @classmethod
    def load(cls, index_dir: Path, expected_corpus_sha256: str) -> "DenseIndex":
        meta_path = index_dir / cls.META_FILE
        emb_path = index_dir / cls.EMBEDDINGS_FILE
        if not meta_path.exists() or not emb_path.exists():
            raise FileNotFoundError(f"Dense index files missing in {index_dir}")

        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        actual_sha = str(meta.get("corpus_sha256", ""))
        if actual_sha != expected_corpus_sha256:
            raise CorpusSyncError(
                f"Dense index SHA mismatch: index={actual_sha!r} != db={expected_corpus_sha256!r}"
            )

        embeddings = np.load(emb_path)
        doc_ids = list(meta["doc_ids"])
        doc_types = list(meta["doc_types"])
        is_active_mask = [bool(x) for x in meta["is_active_mask"]]
        if embeddings.shape[0] != len(doc_ids):
            raise CorpusSyncError(
                f"Dense index row mismatch: embeddings={embeddings.shape[0]} != doc_ids={len(doc_ids)}"
            )

        return cls(
            embeddings=embeddings,
            doc_ids=doc_ids,
            doc_types=doc_types,
            is_active_mask=is_active_mask,
            corpus_sha256=actual_sha,
            model_name=str(meta.get("model_name", "BAAI/bge-m3")),
        )

    def search(
        self,
        query_vec: np.ndarray,
        *,
        top_k: int = 20,
        doc_type_filter: Optional[str] = None,
        include_inactive: bool = False,
    ) -> List[Tuple[str, str, float]]:
        """Exact cosine similarity search returning (doc_id, doc_type, score)."""
        if self.doc_count == 0 or top_k <= 0:
            return []

        q = _l2_normalize(query_vec)
        scores = self._embeddings @ q

        mask = np.ones(self.doc_count, dtype=bool)
        if not include_inactive:
            mask &= self._is_active_mask
        if doc_type_filter is not None:
            mask &= np.asarray([dt == doc_type_filter for dt in self._doc_types], dtype=bool)

        valid_indices = np.flatnonzero(mask)
        if len(valid_indices) == 0:
            return []

        valid_scores = scores[valid_indices]
        k = min(top_k, len(valid_indices))
        top_rel = np.argpartition(valid_scores, -k)[-k:]
        top_rel = top_rel[np.argsort(valid_scores[top_rel])[::-1]]

        return [
            (
                self._doc_ids[int(valid_indices[idx])],
                self._doc_types[int(valid_indices[idx])],
                float(valid_scores[idx]),
            )
            for idx in top_rel
        ]

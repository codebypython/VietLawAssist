"""Cross-Encoder Reranker using BAAI/bge-reranker-v2-m3 with sigmoid calibration."""

from __future__ import annotations

from typing import List, Optional, Protocol, Sequence

from VietLawAssist_Cloud_V2.rag.dense_index import resolve_torch_device


class CrossEncoderReranker(Protocol):
    """Protocol for cross-encoder rerankers returning calibrated [0, 1] scores."""

    model_name: str

    def score_pairs(self, query: str, passages: Sequence[str]) -> List[float]:
        """Return calibrated relevance probabilities in [0.0, 1.0] for each passage."""


class BgeRerankerV2M3:
    """Lazy-loading BAAI/bge-reranker-v2-m3 via transformers AutoModelForSequenceClassification."""

    def __init__(
        self,
        model_name: str = "BAAI/bge-reranker-v2-m3",
        *,
        device: Optional[str] = None,
        max_length: int = 1024,
        batch_size: int = 4,
        use_fp16: Optional[bool] = None,
        min_free_vram_mb: int = 1500,
    ) -> None:
        self.model_name = model_name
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
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        self._device, auto_fp16 = resolve_torch_device(
            self._requested_device,
            "VIETLAW_RERANK_DEVICE",
            min_free_vram_mb=self._min_free_vram_mb,
        )
        self._use_fp16 = auto_fp16 if self._requested_fp16 is None else bool(self._requested_fp16)
        target_dtype = (
            torch.float16
            if (self._use_fp16 and self._device.lower().startswith("cuda"))
            else torch.float32
        )
        self._tokenizer = AutoTokenizer.from_pretrained(self.model_name, use_fast=True)
        self._model = AutoModelForSequenceClassification.from_pretrained(
            self.model_name,
            torch_dtype=target_dtype,
        ).to(self._device)
        self._model.eval()

    def score_pairs(self, query: str, passages: Sequence[str]) -> List[float]:
        if not passages:
            return []
        self._ensure_loaded()
        import torch

        scores: List[float] = []
        with torch.inference_mode():
            for start in range(0, len(passages), self.batch_size):
                batch_passages = list(passages[start : start + self.batch_size])
                pairs = [(query, p) for p in batch_passages]
                encoded = self._tokenizer(
                    pairs,
                    padding=True,
                    truncation=True,
                    max_length=self.max_length,
                    return_tensors="pt",
                ).to(self._device)
                logits = self._model(**encoded).logits.view(-1).float()
                probs = torch.sigmoid(logits).cpu().tolist()
                scores.extend(float(p) for p in probs)
        return scores

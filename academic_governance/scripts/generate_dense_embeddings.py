"""
VietLawAssist Unified — Offline Dense Embeddings Generation Script
==================================================================
Mã hóa 171 bản ghi từ SQLite (143 điều luật + 28 chuyên đề lý luận giáo trình)
thành ma trận vector nhúng 768 chiều chuẩn hóa Euclidean L2.

Tương thích đa chế độ:
- Chế độ 1 (Khuyên dùng): BKAI Vietnamese Bi-Encoder (768-d PhoBERT backbone + pyvi).
- Chế độ 2 (Dự phòng tất định): Feature Hashing Vector Space (MD5 unigram + SHA256 bigram).
Lưu trữ đồng thời tại:
- engine/data/indices/dense_embeddings.npy
- engine/app/data/indices/dense_embeddings.npy
"""

import os
import sys
import json
import argparse
import sqlite3
import numpy as np
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

# Database paths to check
DB_CANDIDATE_PATHS = [
    PROJECT_ROOT / "engine" / "data" / "db" / "law_corpus.db",
    PROJECT_ROOT / "engine" / "app" / "data" / "law_corpus.db",
    PROJECT_ROOT / "engine" / "app" / "data" / "db" / "law_corpus.db",
]

# Output indices paths
OUT_DIRS = [
    PROJECT_ROOT / "engine" / "data" / "indices",
    PROJECT_ROOT / "engine" / "app" / "data" / "indices",
]
OUT_PATHS = [d / "dense_embeddings.npy" for d in OUT_DIRS]

# Model directories to check
MODEL_DIRS = [
    PROJECT_ROOT / "engine" / "app" / "data" / "models" / "bi_encoder",
    PROJECT_ROOT / "engine" / "data" / "models" / "bi_encoder",
]


def find_database_path() -> Path:
    """Tìm đường dẫn SQLite khả dụng."""
    for p in DB_CANDIDATE_PATHS:
        if p.exists():
            return p
    raise FileNotFoundError(f"Cannot find law_corpus.db in any known paths: {DB_CANDIDATE_PATHS}")


def load_corpus_records(db_path: Path) -> list[dict]:
    """Tải đầy đủ các bản ghi luật (200+ điều), lý luận giáo trình và 23 chunks từ SQLite theo đúng thứ tự."""
    records = []
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    try:
        # 1. Điều luật thực định (law_articles)
        cursor.execute(
            "SELECT article_id, law_code, article_number, title, content FROM law_articles ORDER BY id ASC;"
        )
        for r in cursor.fetchall():
            row = dict(r)
            combined_text = f"{row.get('title', '')} {row.get('content', '')}".strip()
            records.append({
                "id": row.get("article_id"),
                "text": combined_text,
                "title": row.get("title", "")
            })

        # 2. Chuyên đề lý luận giáo trình PLDC (textbook_theory)
        try:
            cursor.execute(
                "SELECT id, section_title, keywords, content, key_takeaways, common_misconceptions "
                "FROM textbook_theory ORDER BY id ASC;"
            )
            for r in cursor.fetchall():
                td = dict(r)
                combined_text = (
                    f"Giáo trình PLDC: {td.get('section_title', '')}\n"
                    f"Từ khóa: {td.get('keywords', '')}\n"
                    f"Trọng tâm lý luận: {td.get('key_takeaways', '')}\n"
                    f"Bẫy đề thi: {td.get('common_misconceptions', '')}\n"
                    f"{td.get('content', '')}"
                )
                records.append({
                    "id": str(td["id"]),
                    "text": combined_text,
                    "title": td.get("section_title", "")
                })
        except Exception as e_textbook:
            print(f"[WARN] Could not load textbook_theory: {e_textbook}")

        # 3. 23 Đoạn trích chuẩn barem giáo trình (textbook_chunks)
        try:
            cursor.execute(
                "SELECT id, chapter_number, chapter_title, section_code, section_title, page_range, "
                "keywords, summary, barem_content, legal_basis FROM textbook_chunks ORDER BY id ASC;"
            )
            for r in cursor.fetchall():
                tc = dict(r)
                combined_text = (
                    f"Barem Giáo trình: {tc.get('chapter_title', '')} - {tc.get('section_title', '')}\n"
                    f"Tóm tắt: {tc.get('summary', '')}\n"
                    f"Từ khóa: {tc.get('keywords', '')}\n"
                    f"Nội dung chuẩn barem: {tc.get('barem_content', '')}\n"
                    f"Căn cứ: {tc.get('legal_basis', '')}"
                )
                records.append({
                    "id": f"CHUNK_{tc['id']}",
                    "text": combined_text,
                    "title": tc.get("section_title", "")
                })
        except Exception as e_chunks:
            print(f"[WARN] Could not load textbook_chunks: {e_chunks}")
    finally:
        conn.close()

    return records


def feature_hashing_vector(text: str, dim: int = 768) -> np.ndarray:
    """Tạo vector Feature Hashing 768-d dự phòng (Unigram MD5 + Bigram SHA256)."""
    import hashlib
    vec = np.zeros(dim, dtype=np.float32)
    words = text.lower().split()
    if not words:
        return vec
    for i, w in enumerate(words):
        h1 = int(hashlib.md5(w.encode('utf-8')).hexdigest()[:8], 16) % dim
        vec[h1] += 1.0
        if i < len(words) - 1:
            bg = f"{w}_{words[i+1]}"
            h2 = int(hashlib.sha256(bg.encode('utf-8')).hexdigest()[:8], 16) % dim
            vec[h2] += 1.5

    norm = np.linalg.norm(vec)
    if norm > 0:
        vec /= norm
    return vec


def encode_corpus_with_bi_encoder(records: list[dict], model_path: Path) -> np.ndarray:
    """Mã hóa văn bản bằng mô hình BKAI Bi-Encoder."""
    import torch
    from transformers import AutoTokenizer, AutoModel

    print(f"Loading local Bi-Encoder checkpoint from: {model_path}")
    tokenizer = AutoTokenizer.from_pretrained(str(model_path))
    model = AutoModel.from_pretrained(str(model_path))
    model.eval()

    try:
        from pyvi import ViTokenizer
        has_pyvi = True
    except ImportError:
        has_pyvi = False

    def mean_pooling(model_output, attention_mask):
        token_embeddings = model_output[0]
        input_mask_expanded = attention_mask.unsqueeze(-1).expand(token_embeddings.size()).float()
        return torch.sum(token_embeddings * input_mask_expanded, 1) / torch.clamp(input_mask_expanded.sum(1), min=1e-9)

    def _split_word_windows(text: str, win_words: int = 150, stride: int = 100) -> list[str]:
        words = (text or "").split()
        if len(words) <= win_words:
            return [" ".join(words)] if words else [""]
        windows = []
        idx = 0
        while idx < len(words):
            chunk = " ".join(words[idx : idx + win_words])
            if chunk:
                windows.append(chunk)
            if idx + win_words >= len(words):
                break
            idx += stride
        return windows or [text]

    doc_windows: list[str] = []
    doc_spans: list[tuple[int, int]] = []
    for r in records:
        start = len(doc_windows)
        for win in _split_word_windows(r["text"]):
            tok_win = ViTokenizer.tokenize(win) if (has_pyvi and win.strip()) else win
            doc_windows.append(tok_win)
        doc_spans.append((start, len(doc_windows)))

    window_vecs = []
    batch_size = 16
    print(f"Encoding {len(records)} records ({len(doc_windows)} semantic windows) with batch size {batch_size}...")
    for i in range(0, len(doc_windows), batch_size):
        batch_texts = doc_windows[i : i + batch_size]
        encoded = tokenizer(
            batch_texts,
            padding=True,
            truncation=True,
            max_length=256,
            return_tensors="pt"
        )
        with torch.no_grad():
            outputs = model(**encoded)
            pooled = mean_pooling(outputs, encoded["attention_mask"])
            normalized = torch.nn.functional.normalize(pooled, p=2, dim=1)
            window_vecs.append(normalized.cpu().numpy())

    all_window_matrix = np.vstack(window_vecs).astype(np.float32)
    doc_embeddings = []
    for start, end in doc_spans:
        if end <= start:
            vec = np.zeros(768, dtype=np.float32)
        else:
            # First window (title + summary + keywords) carries 1.25x weight; all windows averaged cleanly
            span_vecs = all_window_matrix[start:end]
            weights = np.ones(len(span_vecs), dtype=np.float32)
            weights[0] = 1.25
            vec = np.average(span_vecs, axis=0, weights=weights)
            norm = float(np.linalg.norm(vec))
            if norm > 0:
                vec = vec / norm
        doc_embeddings.append(vec.astype(np.float32))

    return np.vstack(doc_embeddings).astype(np.float32)


def encode_corpus_fallback(records: list[dict], dim: int = 768) -> np.ndarray:
    """Mã hóa văn bản bằng Feature Hashing khi chưa có checkpoint nơ-ron."""
    print("Using Feature Hashing 768-d deterministic vector encoder...")
    vecs = [feature_hashing_vector(r["text"], dim=dim) for r in records]
    return np.array(vecs, dtype=np.float32)


def generate_dense_embeddings():
    """Hàm chính sinh ma trận nhúng (Bi-Encoder tách biệt hoàn toàn với Feature Hashing)."""
    print("=" * 70)
    print("VIETLAWASSIST UNIFIED — DENSE EMBEDDINGS GENERATOR")
    print("=" * 70)

    db_path = find_database_path()
    print(f"[1/4] Found database at: {db_path}")

    records = load_corpus_records(db_path)
    total_records = len(records)
    print(f"[2/4] Loaded {total_records} records from SQLite.")

    # Tìm local model bi_encoder thực có file weights
    model_path = None
    for md in MODEL_DIRS:
        if (md / "config.json").exists() and any(
            (md / w).exists() for w in ["pytorch_model.bin", "model.safetensors"]
        ):
            model_path = md
            break

    # Kiểm tra torch/transformers
    torch_available = False
    try:
        import torch
        import transformers
        torch_available = True
    except ImportError:
        pass

    fh_matrix = encode_corpus_fallback(records, 768)
    dense_engine_tag = "feature_hashing"

    if model_path and torch_available:
        print(f"[3/4] Generating embeddings using BKAI Bi-Encoder at {model_path}...")
        try:
            emb_matrix = encode_corpus_with_bi_encoder(records, model_path)
            dense_engine_tag = "bi_encoder"
        except Exception as e_enc:
            print(f"[WARN] Bi-Encoder failed: {e_enc}. Falling back to Feature Hashing...")
            emb_matrix = fh_matrix
    else:
        print(f"[3/4] Neural model not present (model_path={model_path}, torch={torch_available}). Using Feature Hashing...")
        emb_matrix = fh_matrix

    print(f"[4/4] Generated matrix shape: {emb_matrix.shape}, dtype: {emb_matrix.dtype}, engine={dense_engine_tag}")
    assert emb_matrix.shape == (total_records, 768), f"Expected shape ({total_records}, 768), got {emb_matrix.shape}"
    assert fh_matrix.shape == (total_records, 768)

    meta_payload = {
        "dense_engine": dense_engine_tag,
        "dim": 768,
        "count": total_records,
        "model_dir": str(model_path) if model_path else None,
        "corpus_ids": [str(r["id"]) for r in records],
    }

    # Lưu đồng bộ cả PhoBERT matrix, Feature Hashing matrix và dense_meta.json ra 2 thư mục
    for out_dir in OUT_DIRS:
        out_dir.mkdir(parents=True, exist_ok=True)
        out_main = out_dir / "dense_embeddings.npy"
        out_fh = out_dir / "dense_embeddings_fh.npy"
        out_meta = out_dir / "dense_meta.json"
        np.save(str(out_main), emb_matrix)
        np.save(str(out_fh), fh_matrix)
        out_meta.write_text(json.dumps(meta_payload, ensure_ascii=False, indent=2), encoding="utf-8")
        file_size_kb = round(os.path.getsize(str(out_main)) / 1024, 2)
        print(f"[SUCCESS] Saved dense embeddings ({dense_engine_tag}) to: {out_main} ({file_size_kb} KB)")
        print(f"[SUCCESS] Saved FH fallback matrix & dense_meta.json in: {out_dir}")

    print("=" * 70)
    return emb_matrix


def main():
    parser = argparse.ArgumentParser(description="Generate Dense Embeddings for VietLaw Corpus")
    args = parser.parse_args()
    generate_dense_embeddings()


if __name__ == "__main__":
    main()

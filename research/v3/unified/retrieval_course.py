"""Build an offline textbook-only compatibility catalog from the tracked course units."""

from __future__ import annotations

import argparse
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from VietLawAssist_Cloud_V2.data.build_databases import (
    DEFAULT_CANONICAL_CURRICULUM_PATH,
    _collect_textbook_chunks_from_canonical,
    compute_corpus_sha256,
    load_schema_sections,
)


def build_course_catalog(path: Path, source: Path = DEFAULT_CANONICAL_CURRICULUM_PATH) -> dict:
    """Materialize approved curriculum FTS5 without copying any statutory rows."""
    path = Path(path).resolve()
    if path.exists():
        raise FileExistsError(path)
    records = _collect_textbook_chunks_from_canonical(source)
    if not records or not all(record["chunk_id"] and record["content"] for record in records):
        raise ValueError("Missing curriculum evidence")
    digest = compute_corpus_sha256([], records, [])
    schema, _ = load_schema_sections()
    path.parent.mkdir(parents=True, exist_ok=True)
    metadata = {
        "corpus_sha256": digest,
        "source_sha256": sha256(source.read_bytes()).hexdigest(),
        "textbook_chunk_count": str(len(records)),
    }
    with TemporaryDirectory(dir=path.parent, prefix="build-course-") as workspace:
        output = Path(workspace) / "curriculum.sqlite"
        with closing(sqlite3.connect(output)) as con:
            con.executescript(schema)
            con.executemany("""
                INSERT INTO textbook_chunks (
                    chunk_id, chapter_number, chapter_title, section_title,
                    content, content_norm, keywords
                ) VALUES (
                    :chunk_id, :chapter_number, :chapter_title, :section_title,
                    :content, :content_norm, :keywords
                )
            """, records)
            con.executemany("INSERT INTO corpus_metadata (key,value) VALUES (?,?)", metadata.items())
            con.commit()
            if con.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise ValueError("Curriculum index failed SQLite integrity check")
        output.rename(path)
    return {**metadata, "path": str(path), "db_sha256": sha256(path.read_bytes()).hexdigest()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--source", type=Path, default=DEFAULT_CANONICAL_CURRICULUM_PATH)
    args = parser.parse_args()
    print(json.dumps(build_course_catalog(args.out, args.source), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

-- ============================================================================
-- VietLawAssist Cloud V2 — Frozen Database Schema Contract (corpus_schema.sql)
-- ============================================================================
-- Architecture: Strict Dual-DB Separation
--   1) vietlaw_v2.db : Immutable read-only legal corpus (?mode=ro at runtime)
--   2) sessions.db   : Read-write session history & Data Flywheel (WAL mode)
-- ============================================================================

-- ----------------------------------------------------------------------------
-- SECTION 1: vietlaw_v2.db (Read-Only Corpus & FTS5 Index)
-- ----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS corpus_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS articles (
    id TEXT PRIMARY KEY,
    law_code TEXT NOT NULL,
    law_name TEXT NOT NULL,
    article_number INTEGER NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    content_norm TEXT NOT NULL,
    chapter TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    effective_date TEXT,
    source_doc TEXT,
    verification_status TEXT NOT NULL DEFAULT 'curated_unverified',
    verification_source TEXT
);

CREATE INDEX IF NOT EXISTS IDX_articles_law_num
    ON articles (law_code, article_number);

CREATE VIRTUAL TABLE IF NOT EXISTS articles_fts USING fts5(
    title,
    content,
    content_norm,
    id UNINDEXED,
    law_code UNINDEXED,
    article_number UNINDEXED,
    content='articles',
    content_rowid='rowid',
    tokenize='unicode61 remove_diacritics 0'
);

CREATE TRIGGER IF NOT EXISTS articles_ai AFTER INSERT ON articles BEGIN
    INSERT INTO articles_fts(rowid, title, content, content_norm, id, law_code, article_number)
    VALUES (new.rowid, new.title, new.content, new.content_norm, new.id, new.law_code, new.article_number);
END;

CREATE TRIGGER IF NOT EXISTS articles_ad AFTER DELETE ON articles BEGIN
    INSERT INTO articles_fts(articles_fts, rowid, title, content, content_norm, id, law_code, article_number)
    VALUES ('delete', old.rowid, old.title, old.content, old.content_norm, old.id, old.law_code, old.article_number);
END;

CREATE TRIGGER IF NOT EXISTS articles_au AFTER UPDATE ON articles BEGIN
    INSERT INTO articles_fts(articles_fts, rowid, title, content, content_norm, id, law_code, article_number)
    VALUES ('delete', old.rowid, old.title, old.content, old.content_norm, old.id, old.law_code, old.article_number);
    INSERT INTO articles_fts(rowid, title, content, content_norm, id, law_code, article_number)
    VALUES (new.rowid, new.title, new.content, new.content_norm, new.id, new.law_code, new.article_number);
END;

CREATE TABLE IF NOT EXISTS article_clauses (
    clause_id TEXT PRIMARY KEY,
    article_id TEXT NOT NULL REFERENCES articles(id),
    law_code TEXT NOT NULL,
    article_number INTEGER NOT NULL,
    clause_number INTEGER NOT NULL,
    content TEXT NOT NULL,
    content_norm TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS IDX_article_clauses_art
    ON article_clauses (article_id, clause_number);

CREATE TABLE IF NOT EXISTS textbook_chunks (
    chunk_id TEXT PRIMARY KEY,
    chapter_number INTEGER NOT NULL,
    chapter_title TEXT NOT NULL,
    section_title TEXT NOT NULL,
    content TEXT NOT NULL,
    content_norm TEXT NOT NULL,
    keywords TEXT
);

CREATE INDEX IF NOT EXISTS IDX_textbook_chapter
    ON textbook_chunks (chapter_number);

CREATE VIRTUAL TABLE IF NOT EXISTS textbook_fts USING fts5(
    chapter_title,
    section_title,
    content,
    content_norm,
    keywords,
    chunk_id UNINDEXED,
    chapter_number UNINDEXED,
    content='textbook_chunks',
    content_rowid='rowid',
    tokenize='unicode61 remove_diacritics 0'
);

CREATE TRIGGER IF NOT EXISTS textbook_ai AFTER INSERT ON textbook_chunks BEGIN
    INSERT INTO textbook_fts(rowid, chapter_title, section_title, content, content_norm, keywords, chunk_id, chapter_number)
    VALUES (new.rowid, new.chapter_title, new.section_title, new.content, new.content_norm, new.keywords, new.chunk_id, new.chapter_number);
END;

CREATE TRIGGER IF NOT EXISTS textbook_ad AFTER DELETE ON textbook_chunks BEGIN
    INSERT INTO textbook_fts(textbook_fts, rowid, chapter_title, section_title, content, content_norm, keywords, chunk_id, chapter_number)
    VALUES ('delete', old.rowid, old.chapter_title, old.section_title, old.content, old.content_norm, old.keywords, old.chunk_id, old.chapter_number);
END;

CREATE TRIGGER IF NOT EXISTS textbook_au AFTER UPDATE ON textbook_chunks BEGIN
    INSERT INTO textbook_fts(textbook_fts, rowid, chapter_title, section_title, content, content_norm, keywords, chunk_id, chapter_number)
    VALUES ('delete', old.rowid, old.chapter_title, old.section_title, old.content, old.content_norm, old.keywords, old.chunk_id, old.chapter_number);
    INSERT INTO textbook_fts(rowid, chapter_title, section_title, content, content_norm, keywords, chunk_id, chapter_number)
    VALUES (new.rowid, new.chapter_title, new.section_title, new.content, new.content_norm, new.keywords, new.chunk_id, new.chapter_number);
END;

-- ----------------------------------------------------------------------------
-- SECTION 2: sessions.db (Read-Write Sessions & Data Flywheel — WAL Mode)
-- ----------------------------------------------------------------------------

PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;

CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_mode TEXT NOT NULL DEFAULT 'AUTO',
    structured_state_json TEXT
);

CREATE TABLE IF NOT EXISTS turns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
    turn_index INTEGER NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('user', 'assistant', 'system')),
    content TEXT NOT NULL,
    mode TEXT,
    provenance_json TEXT,
    telemetry_json TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS IDX_turns_session_created
    ON turns (session_id, created_at);

CREATE TABLE IF NOT EXISTS feedback_flywheel (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT REFERENCES sessions(session_id) ON DELETE SET NULL,
    turn_id INTEGER REFERENCES turns(id) ON DELETE SET NULL,
    query TEXT NOT NULL,
    mode TEXT NOT NULL,
    rating INTEGER NOT NULL CHECK(rating IN (-1, 1)),
    error_category TEXT,
    correction_note TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS IDX_feedback_mode_created
    ON feedback_flywheel (mode, created_at);

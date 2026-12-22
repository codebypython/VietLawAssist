from pathlib import Path
import hashlib
import sqlite3

import pytest

from research.v3.knowledge.inventory import (
    ACTIONS, RightsStatus, SourceChanged, audit_legal_db, audit_ocr_metadata,
    audit_sources, authorize, safe_source, verify_sha,
)


def test_static_sqlite_read_only_and_counts(tmp_path):
    path = tmp_path / 'law.sqlite'
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE articles (id TEXT PRIMARY KEY, law_code TEXT, article_number TEXT,
                                   verification_status TEXT);
            CREATE TABLE article_clauses (article_id TEXT REFERENCES articles(id));
            CREATE TABLE textbook_chunks (id INTEGER);
            CREATE TABLE corpus_metadata (key TEXT PRIMARY KEY, value TEXT);
            INSERT INTO articles VALUES ('A-1', 'A', '1', 'verified_official');
            INSERT INTO articles VALUES ('B-1', 'B', '1', 'pending');
            INSERT INTO article_clauses VALUES ('A-1');
            INSERT INTO corpus_metadata VALUES ('schema_version', 'test');
        """)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    result = audit_legal_db(path, digest)
    assert result['counts'] == dict(articles=2, article_clauses=1, textbook_chunks=0)
    assert result['by_law'] == {'A':1, 'B':1}
    assert result['source_tags'] == {'pending':1, 'verified_official':1}
    assert result['checks'] == dict(quick_check='ok', foreign_key_violations=0)
    assert 'text' not in repr(result).replace('textbook_chunks','')
    assert verify_sha(path, digest)['sha256'] == digest
    path.with_name(path.name+'-wal').touch()
    with pytest.raises(SourceChanged, match='sidecar'):
        audit_legal_db(path, digest)


def test_sha_and_path_fail_closed(tmp_path):
    path = tmp_path/'source'
    path.write_bytes(b'a')
    with pytest.raises(SourceChanged, match='digest'):
        verify_sha(path, '0'*64)
    with pytest.raises(SourceChanged, match='absolute'):
        safe_source(Path('some-source'))
    with pytest.raises(SourceChanged, match='traversal'):
        safe_source(tmp_path/'..'/'source')


def test_ocr_metadata_only(tmp_path):
    path = tmp_path / 'textbook.sqlite'
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE articles (id INT);
            CREATE TABLE article_clauses (id INT);
            CREATE TABLE textbook_chunks (chunk_id INTEGER, content TEXT);
            CREATE TABLE pages (printed TEXT, edition_id TEXT, raw_text TEXT);
            CREATE TABLE chapters (id INT);
            CREATE TABLE sections (id INT);
            CREATE TABLE provenance (chunk_id INT, review TEXT);
            CREATE TABLE corpus_metadata (key TEXT, value TEXT);
            INSERT INTO textbook_chunks VALUES (1, 'MUST-NOT-EXPORT'), (2, 'MUST-NOT-EXPORT');
            INSERT INTO pages VALUES ('01', 'edition-X', 'MUST-NOT-EXPORT'), (NULL, 'edition-X', '');
            INSERT INTO provenance VALUES (1, 'pending'), (2, 'image_checked_by_C');
        """)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    observed = audit_ocr_metadata(path, digest)
    assert observed['counts']['textbook_chunks'] == 2
    assert observed['page_map'] == dict(printed=1, missing_printed=1)
    assert observed['review'] == {'pending':1, 'image_checked_by_C':1}
    assert 'MUST-NOT-EXPORT' not in repr(observed)


@pytest.mark.parametrize('status', ['UNKNOWN', 'DENIED'])
def test_unknown_and_denied_are_action_specific(status):
    rights = {action: {
        'status': status, 'scope': [], 'evidence_ids': ['E1']
    } for action in ACTIONS}
    rights['read'] = {'status': 'ALLOWED','scope': ['qa_metadata'],'evidence_ids':['E1']}
    assert authorize(rights, ('read',), 'qa_metadata')
    assert not authorize(rights, ('read', 'train'), 'qa_metadata')
    assert not authorize(rights, ('read',), 'legal_content')
    assert not authorize(rights, ('read',), 'unspecified')
    assert not authorize(rights, (), 'qa_metadata')
    assert RightsStatus(status).value == status


@pytest.mark.parametrize('changes', [{'scope': ['*']}, {'evidence_ids': []},
                                    {'valid_until_exclusive':'2000-01-01'},
                                    {'valid_until_exclusive':'bad'}, {'scope':'qa_metadata'}, {'evidence_ids':'E1'}])
def test_reject_wildcard_missing_and_expired_permissions(changes):
    read = {'status':'ALLOWED','scope':['qa_metadata'],'evidence_ids':['E1'],**changes}
    assert not authorize({'read': read}, ('read',), 'qa_metadata')


def test_locked_inventory_and_source_boundaries():
    base = Path('C:/Users/kien1/.codex/vietlaw-v3')
    foundation = Path('C:/Users/kien1/.codex/worktrees/vla-v3-foundation/PBL6_VietLawAssist_Unified')
    if not (base/'02-planning/PLAN-MANIFEST.json').is_file():
        pytest.fail('K01 locked inputs unavailable, no successful integration probe')
    inventory = audit_sources(base, foundation, '2026-12-14T00:00:00Z')
    observed = {row['source_id']:row for row in inventory['sources']}
    expected = {
        'P18':('articles',714), 'QA-FOUNDATION':('articles',263),
        'LAW180-HIST':('articles',264), 'F-STATUTES':('article_keys',882),
        'F-CURRICULUM':('units',71), 'F-STUDY-CONCEPTS':('concepts',57),
        'F-LEARNING':('sections',185), 'TEXTBOOK-OCR':('textbook_chunks',1348),
    }
    for source,(count, number) in expected.items():
        assert observed[source]['counts'][count] == number
        assert observed[source]['pin_status'] == 'VERIFIED'
    assert observed['P18']['counts']['article_clauses'] == 2280
    assert observed['QA-FOUNDATION']['counts']['article_clauses'] == 1154
    assert observed['LAW180-HIST']['counts']['article_clauses'] == 1162
    assert observed['F-STUDY-CONCEPTS']['counts']['families'] == 26
    assert observed['TEXTBOOK-OCR']['review']['pending'] == 1323
    assert observed['TEXTBOOK-PDF']['pin_status'] == 'EVIDENCE_ONLY'
    assert observed['DUT-RUBRIC-MATRIX']['pin_status'] == 'VERIFIED'
    assert not authorize(observed['DUT-RUBRIC-MATRIX']['rights'], ('read',), 'rubric_content')
    assert inventory['statute_key_overlap'] == dict(shared=714, seed_only=168, p18_only=0)
    for source in observed.values():
        assert set(source['rights']) == set(ACTIONS)
        assert not authorize(source['rights'], ('read','store','train'), 'v3_training')
    assert not authorize(observed['TEXTBOOK-OCR']['rights'], ('read',), 'ocr_content')

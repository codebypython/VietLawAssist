"""Inventory the pinned knowledge inputs without copying their contents."""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timezone
from enum import StrEnum
import hashlib
from html import escape
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from uuid import uuid4


ACTIONS = ('read', 'store', 'train', 'cloud', 'distribute')
PLAN_SHA = '7b07ca923d338a820d5f0506272d14569e43bb472a30c982c67e2f60d6dd44ca'
F_SHA = '44f2f5db6c670c2e6866373b7e626d57704a10b3'
P18_PARENT = '4a366391c89bfc61ef4bcbc5906dac3357c23413'
CLOUD_ROOT = 'VietLawAssist_Cloud_V2/'
SEED_DIRECTORY = CLOUD_ROOT + 'data/canonical_2026/'
METADATA_KEYS = ('schema_version', 'source_sha256', 'corpus_sha256')


class SourceChanged(RuntimeError):
    """The pinned source cannot be verified as a static regular file."""


class RightsStatus(StrEnum):
    ALLOWED = 'ALLOWED'
    DENIED = 'DENIED'
    UNKNOWN = 'UNKNOWN'


def authorize(rights: dict, actions: tuple[str, ...], scope: str,
              *, on_date: date | None = None) -> bool:
    """Fail closed when a requested action lacks a current decision for this scope."""
    on_date = on_date or datetime.now(timezone.utc).date()
    if not scope or '*' in scope or not actions:
        return False
    for action in actions:
        if action not in ACTIONS:
            return False
        decision = rights.get(action, {})
        if not isinstance(decision, dict) or decision.get('status') != RightsStatus.ALLOWED:
            return False
        scopes = decision.get('scope')
        evidence_ids = decision.get('evidence_ids')
        if (not isinstance(scopes, list) or scope not in scopes
                or not isinstance(evidence_ids, list) or not evidence_ids
                or any(not isinstance(item, str) or not item for item in evidence_ids)):
            return False
        try:
            expiry = decision.get('valid_until_exclusive')
            starts = decision.get('valid_from')
            for boundary in (starts, expiry):
                if boundary is not None and (not isinstance(boundary, str) or
                        date.fromisoformat(boundary).isoformat() != boundary):
                    return False
            if (expiry and on_date >= date.fromisoformat(expiry)) or (
                starts and on_date < date.fromisoformat(starts)
            ):
                return False
        except (ValueError, TypeError):
            return False
    return True


def safe_source(path: Path, *, existing: bool = True) -> None:
    if not path.is_absolute():
        raise SourceChanged('source path must be absolute')
    if '..' in path.parts:
        raise SourceChanged('path traversal')
    for candidate in (path, *path.parents):
        try:
            info = candidate.lstat()
        except FileNotFoundError:
            continue
        if (stat.S_ISLNK(info.st_mode)
                or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise SourceChanged('symlink or reparse point')
    if existing and not path.is_file():
        raise SourceChanged('source is missing or is not a regular file')


def file_digest(path: Path) -> str:
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def verify_sha(path: Path, expected: str) -> dict:
    safe_source(path)
    if re.fullmatch('[0-9a-f]{64}', expected) is None:
        raise SourceChanged('expected digest is invalid')
    before = path.stat()
    sha256 = file_digest(path)
    after = path.stat()
    version = lambda info: (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
    if sha256 != expected or version(before) != version(after):
        raise SourceChanged(f'source digest mismatch: {path.name}')
    return {'sha256': sha256, 'bytes': after.st_size}


def ensure_static_db(path: Path) -> None:
    for suffix in ('-wal', '-shm', '-journal'):
        if os.path.lexists(path.with_name(path.name + suffix)):
            raise SourceChanged('SQLite sidecar present; use a verified static snapshot')


@contextmanager
def static_db(path: Path, expected: str):
    ensure_static_db(path)
    info = verify_sha(path, expected)
    uri = path.as_uri() + '?mode=ro&immutable=1'
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute('PRAGMA query_only = ON')
        db.execute('PRAGMA trusted_schema = OFF')
        yield db, info
    ensure_static_db(path)
    verify_sha(path, expected)


def db_common(db: sqlite3.Connection, tables: tuple[str, ...]) -> dict:
    # All identifiers originate in a closed list maintained by the caller.
    counts = {table: db.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
              for table in tables}
    quick = db.execute('PRAGMA quick_check').fetchall()
    violations = len(db.execute('PRAGMA foreign_key_check').fetchall())
    if quick != [('ok',)] or violations:
        raise SourceChanged('integrity check failed')
    metadata = dict(db.execute(
        'SELECT key, value FROM corpus_metadata WHERE key IN (?, ?, ?) ORDER BY key',
        METADATA_KEYS,
    ))
    return {'counts': counts, 'metadata': metadata,
            'checks': {'quick_check': 'ok', 'foreign_key_violations': violations}}


def _audit_legal_db(path: Path, expected: str) -> tuple[dict, set[tuple[str, str]]]:
    with static_db(path, expected) as (db, info):
        observed = db_common(db, ('articles', 'article_clauses', 'textbook_chunks'))
        observed['by_law'] = dict(db.execute(
            'SELECT law_code, COUNT(*) FROM articles GROUP BY law_code ORDER BY law_code'))
        observed['source_tags'] = dict(db.execute(
            "SELECT COALESCE(verification_status, 'missing'), COUNT(*) "
            "FROM articles GROUP BY verification_status ORDER BY verification_status"))
        keys = {(str(code), str(article)) for code, article in db.execute(
            'SELECT law_code, article_number FROM articles')}
        observed['distinct_article_keys'] = len(keys)
    return {**info, **observed}, keys


def audit_legal_db(path: Path, expected: str) -> dict:
    return _audit_legal_db(path, expected)[0]


def audit_ocr_metadata(path: Path, expected: str) -> dict:
    tables = ('articles', 'article_clauses', 'textbook_chunks',
              'pages', 'chapters', 'sections', 'provenance')
    with static_db(path, expected) as (db, info):
        observed = db_common(db, tables)
        observed['review'] = dict(db.execute(
            "SELECT COALESCE(review, 'missing'), COUNT(*) FROM provenance "
            "GROUP BY review ORDER BY review"))
        printed = db.execute("SELECT COUNT(NULLIF(TRIM(printed), '')) FROM pages").fetchone()[0]
        observed['page_map'] = {
            'printed': printed, 'missing_printed': observed['counts']['pages'] - printed}
        observed['edition_ids'] = [
            row[0] for row in db.execute('SELECT DISTINCT edition_id FROM pages ORDER BY edition_id')]
        count = db.execute(
            'SELECT COUNT(*) FROM textbook_chunks AS t LEFT JOIN provenance AS p '
            'ON t.chunk_id = p.chunk_id WHERE p.chunk_id IS NULL').fetchone()[0]
        observed['without_provenance'] = count
    return {**info, **observed}


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise SourceChanged('duplicate JSON key')
        result[key] = value
    return result


def _invalid_constant(value):
    raise SourceChanged(f'invalid JSON constant {value}')


def _read_json(path: Path) -> dict:
    return json.loads(path.read_bytes().decode('utf-8-sig'), object_pairs_hook=_unique_pairs,
                      parse_constant=_invalid_constant)


def _json_summary(kind: str, content: dict) -> tuple[dict, set[tuple[str, str]]]:
    keys = set()
    facts = {}
    if kind == 'statutes':
        document_codes = [document['code'] for document in content['documents']]
        by_law = Counter()
        for document in content['documents']:
            for article in document['articles']:
                code = document['code']
                keys.add((code, str(article['article_number'])))
                by_law[code] += 1
        counts = dict(documents=len(document_codes), articles=sum(by_law.values()),
                      article_keys=len(keys), distinct_documents=len(set(document_codes)))
        facts['by_law'] = dict(sorted(by_law.items()))
    elif kind == 'curriculum':
        units = content['units']
        counts = dict(units=len(units), distinct_units=len({row['unit_code'] for row in units}))
    elif kind == 'concepts':
        concepts = content['concepts']
        counts = dict(concepts=len(concepts), sources=len(content['sources']),
                      illustrations=len(content['illustrations']),
                      distinct_concepts=len({row['key'] for row in concepts}),
                      families=len(content['families']),
                      families_used=len({row['family'] for row in concepts}))
    elif kind == 'learning':
        chapters = content['chapters']
        sections = [s for ch in chapters for s in ch['sections']]
        counts = dict(chapters=len(chapters), sections=len(sections),
                      distinct_sections=len({section['id'] for section in sections}),
                      sections_with_explanation=sum(bool(s.get('study')) for s in sections),
                      sections_with_example=sum(bool(s.get('example')) for s in sections))
        facts['sections_by_chapter'] = [len(ch['sections']) for ch in chapters]
    else:
        raise SourceChanged('invalid source kind')
    return {'counts': counts, 'schema_version': content.get('schema_version'), **facts}, keys


@dataclass(frozen=True)
class SourceSpec:
    id: str
    root: str
    locator: str
    pin: str
    kind: str
    version: str
    class_name: str
    role: str
    evidence_id: str
    required: bool = True


SOURCES = (
    SourceSpec('P18', 'vla', 'rebuilt-v18/webroot/civil.db',
               '15a9a2c3674db69ff1c85fab6bfc3776356a4cdd3ac2611c5242487f368297ef',
               'legal_db', 'V15 Beta / Modal v18', 'law_bundle',
               'Đối chứng P18 đã đóng gói. Chờ tái xác minh căn cứ theo điều, khoản, điểm.', 'P04'),
    SourceSpec('F-STATUTES', 'foundation', SEED_DIRECTORY + 'canonical_statutes_2026.json',
               '9ef3871bea0ac02fd86535b564cf92d643ff04f0c7259595841d547d506356dd',
               'statutes', F_SHA, 'legal_seed',
               'Seed để thẩm định. Chưa xác nhận nguyên văn, hiệu lực hoặc quyền từng văn bản.', 'F-SEED'),
    SourceSpec('QA-FOUNDATION', 'vla', 'qa-frozen/' + CLOUD_ROOT + 'runtime_data/vietlaw_v2.db',
               'e6287e6d7e30cbb568229c54ad2bdd9c6a5b710af8699b9f2d95b9b147eaad1e',
               'legal_db', 'Foundation QA', 'qa_fixture', 'Fixture riêng cho hồi quy trên CPU.', 'QA'),
    SourceSpec('LAW180-HIST', 'vla', 'historical-law180.db',
               '274ecad6d545b192d548e969160ce7d48df678f19a19ea79bcc55d95390f001f',
               'legal_db', 'Historical LAW180', 'historical_fixture', 'Chỉ đối chứng catalog lịch sử.', 'LAW180'),
    SourceSpec('F-STUDY-CONCEPTS', 'foundation', CLOUD_ROOT + 'data/study_concepts.json',
               '1fb1750cc77cc8c720dc7569ec2aa114a78a9b1fe6fe01d100e4ebee7df34acf',
               'concepts', F_SHA, 'academic_seed',
               'Metadata khái niệm. Chờ xác nhận tác giả, phạm vi quyền và nguồn dẫn.', 'P05'),
    SourceSpec('F-LEARNING', 'foundation', CLOUD_ROOT + 'frontend/src/views/learning.json',
               'f53711c5a8010fef3656ca2e8c5b3d376dc1e7b893dfb7bf68c61e6e224ffd8a',
               'learning', F_SHA, 'academic_seed',
               'Diễn giải và ví dụ do dự án soạn. Chờ xác nhận quyền cho V3 và thẩm định vị trí.', 'P05'),
    SourceSpec('F-CURRICULUM', 'foundation', SEED_DIRECTORY + 'canonical_curriculum_2026.json',
               '045baefa097fcd732a22b678f9ea0f5adb9cd8c1add52215670dd68b5b3ecd19',
               'curriculum', F_SHA, 'academic_seed',
               'Đơn vị chương trình độc lập. Chờ rà quyền, khái niệm và liên kết pháp luật.', 'F-SEED'),
    SourceSpec('DUT-RUBRIC-MATRIX', 'foundation',
               'academic_governance/defense_20261211/Ma_Tran_Minh_Chung_Rubric.md',
               '76551d6b7718354bfa6684f9e48176d36913aea6aef171285cebe7f050ccf4c6',
               'hash_only', F_SHA, 'rubric_reference',
               'Chỉ định danh ma trận minh chứng. Chờ phê duyệt giảng viên và căn cứ quyền.', 'P05',
               required=False),
    SourceSpec('TEXTBOOK-OCR', 'absolute', 'D:/VietLawData/textbook-c-20261213/release/textbook.sqlite',
               '89c1b3a598aa4243989600525a2c3f1b4f85af6139305c1792bf0095494e3cd7',
               'ocr', 'textbook-c/1.0', 'private_ocr',
               'Thống kê cấu trúc. Chứng cứ quyền số hoặc cấp phép dẫn xuất chưa đủ.', 'TEXTBOOK-RIGHTS',
               required=False),
    SourceSpec('TEXTBOOK-PDF', 'metadata', 'TEXTBOOK-OCR:corpus_metadata.source_sha256',
               '021d8ee053e1ddbbd077003b5ee0f1f6abb8880d5a6f984b4f1a948a2ab2c5ff',
               'reference', '2023 / ISBN 978-604-73-9848-5', 'private_pdf',
               'Dấu vết ấn bản nhận từ hồ sơ. Đường dẫn bản số và chứng cứ quyền cần xác minh riêng.',
               'TEXTBOOK-RIGHTS', required=False),
)


def _decision(status: RightsStatus, scope: list[str], evidence: tuple[str, ...],
              basis: str) -> dict:
    return {'status': status.value, 'scope': scope, 'evidence_ids': list(evidence),
            'basis': basis, 'actor': '03', 'reviewer': None, 'valid_from': None,
            'valid_until_exclusive': None, 'region': 'VN', 'destination': None,
            'recipient': None, 'retention': None, 'withdrawal': 'Khoá mở rộng sử dụng khi quyền thay đổi',
            'attribution': None}


def _rights(spec: SourceSpec) -> dict:
    restricted = {'private_ocr', 'private_pdf'}
    rules = {
        action: _decision(RightsStatus.UNKNOWN, [], (spec.evidence_id,),
                          'Chưa có bằng chứng cho thao tác và phạm vi V3.')
        for action in ACTIONS
    }
    for action in ('read', 'store'):
        rules[action] = _decision(
            RightsStatus.ALLOWED, ['inventory_metadata'], ('GOAL-03', spec.evidence_id),
            'Cho phép kiểm tra nguồn tĩnh và ghi thống kê phục vụ K01.')
        rules[action]['destination'] = 'owner 03 / máy nội bộ'
        rules[action]['recipient'] = 'owner 03'
        rules[action]['retention'] = 'Metadata trong bằng chứng K01 theo kế hoạch'
        rules[action]['attribution'] = 'Ghi source_id, phiên bản, nguồn và quyền.'
    if spec.class_name in {'historical_fixture', 'qa_fixture'}:
        rules['read']['scope'].append('fixture_replay')
        rules['train'] = _decision(RightsStatus.DENIED, [], ('GOAL-03', spec.evidence_id),
                                   'Fixture đối chứng tách khỏi tập huấn luyện V3.')
    if spec.class_name in restricted:
        for action in ('train', 'cloud', 'distribute'):
            rules[action] = _decision(
                RightsStatus.DENIED, [], ('GOAL-03', 'P07', spec.evidence_id),
                'Kế hoạch chặn sử dụng bản số và OCR đối với thao tác này khi thiếu căn cứ riêng.')
    return rules


def _file_evidence(path: Path) -> dict:
    safe_source(path)
    return {'uri': path.as_uri(), 'sha256': file_digest(path), 'bytes': path.stat().st_size}


def evidence_index(base: Path, foundation: Path) -> dict:
    p = base / '02-planning'
    a = base / '01-foundation'
    paths = {
        'GOAL-03': p / 'GOAL-03-KNOWLEDGE.md',
        'P04': p / '04-LEGAL-CORPUS.md',
        'P05': p / '05-ACADEMIC-CORPUS.md',
        'P07': p / '07-DATA-RIGHTS-AND-QUALITY.md',
        'F-SEED': foundation / SEED_DIRECTORY / 'seed_manifest.json',
        'QA': a / 'qa-inputs.json',
        'LAW180': a / 'historical-law180.json',
        'P18': a / 'PRODUCTION-RECONCILIATION.md',
    }
    result = {key: _file_evidence(path) for key, path in paths.items()}
    path = base.parent / 'vietlaw-coordination/cloud-v2/textbook-c/v14/RIGHTS.md'
    result['TEXTBOOK-RIGHTS'] = (_file_evidence(path) if path.is_file() else
                                 {'uri': path.as_uri(), 'sha256': None, 'bytes': None})
    return result


def _verified_plan(base: Path) -> None:
    plan = base / '02-planning'
    manifest_path = plan / 'PLAN-MANIFEST.json'
    verify_sha(manifest_path, PLAN_SHA)
    manifest = _read_json(manifest_path)
    for name in ('04-LEGAL-CORPUS.md', '05-ACADEMIC-CORPUS.md', '07-DATA-RIGHTS-AND-QUALITY.md',
                 'GOAL-03-KNOWLEDGE.md'):
        pin = manifest['files'][name]
        if verify_sha(plan / name, pin['sha256'])['bytes'] != pin['bytes']:
            raise SourceChanged('locked plan file size mismatch')


def _source_entry(spec: SourceSpec, base: Path, foundation: Path, at_utc: str) -> tuple[dict, set]:
    row = {'source_id': spec.id, 'version': spec.version, 'classification': spec.class_name,
           'purpose': spec.role, 'expected_sha256': spec.pin, 'logical_sha256': None,
           'checked_at_utc': at_utc, 'human_review_status': 'PENDING',
           'pin_status': 'EVIDENCE_ONLY', 'source_uri': spec.locator, 'rights': _rights(spec),
           'rights_holder': None, 'license': None, 'official_verification': 'PENDING',
           'required_for_intake': spec.required, 'blocked_for_v3_training': True}
    if spec.kind == 'reference':
        return row, set()
    if spec.class_name == 'law_bundle':
        row['git_parent'] = P18_PARENT
    if spec.class_name in {'legal_seed', 'law_bundle'}:
        row['source_attribution'] = 'Cơ quan ban hành và bản đã xác minh ghi theo từng văn bản ở K06.'
    if spec.class_name == 'private_ocr':
        row['rights_holder'] = 'Chưa xác nhận chủ thể quyền số.'
    roots = {'vla': base, 'foundation': foundation, 'absolute': Path()}
    path = roots[spec.root] / spec.locator
    row['source_uri'] = path.as_uri()
    try:
        if spec.kind == 'legal_db':
            facts, keys = _audit_legal_db(path, spec.pin)
        elif spec.kind == 'ocr':
            facts, keys = audit_ocr_metadata(path, spec.pin), set()
        elif spec.kind == 'hash_only':
            facts, keys = verify_sha(path, spec.pin), set()
        else:
            info = verify_sha(path, spec.pin)
            facts, keys = _json_summary(spec.kind, _read_json(path))
            verify_sha(path, spec.pin)
            facts.update(info)
    except (SourceChanged, OSError, sqlite3.Error, LookupError, ValueError) as exc:
        row.update(pin_status='QUARANTINED', reason=f'{type(exc).__name__}: verified intake failed',
                   rights={a: _decision(RightsStatus.DENIED, [], (spec.evidence_id,),
                                        'Nguồn đang cách ly theo xác minh byte.') for a in ACTIONS})
        return row, set()
    row.update(facts, pin_status='VERIFIED')
    row['logical_sha256'] = row.get('metadata', {}).get('corpus_sha256')
    if row['logical_sha256']:
        row['logical_sha256_provenance'] = 'declared SQLite corpus_metadata; kept separate from byte SHA'
    return row, keys


def audit_sources(base: Path, foundation: Path, at_utc: str) -> dict:
    _verified_plan(base)
    evidence = evidence_index(base, foundation)
    sources = []
    article_keys = {}
    for spec in SOURCES:
        row, keys = _source_entry(spec, base, foundation, at_utc)
        sources.append(row)
        article_keys[spec.id] = keys
    by_id = {row['source_id']: row for row in sources}
    f_row = by_id['F-STATUTES']
    manifest_path = foundation / SEED_DIRECTORY / 'seed_manifest.json'
    verify_sha(manifest_path, '98b2b1c490ebc1e38698db4e3e8861ba327fa22c73afae2e2dc5a51918ad33d5')
    seed_manifest = _read_json(manifest_path)
    if f_row['pin_status'] == 'VERIFIED' and seed_manifest['statutes_sha256'] == f_row['sha256']:
        f_row['logical_sha256'] = seed_manifest['corpus_logical_sha256']
        f_row['logical_sha256_provenance'] = 'declared Foundation seed_manifest.json; K01 does not recompute'
    ocr = by_id['TEXTBOOK-OCR']
    pdf = by_id['TEXTBOOK-PDF']
    pdf['claimed_sha256_confirmed_in_ocr_metadata'] = (
        ocr.get('metadata', {}).get('source_sha256') == pdf['expected_sha256'])
    pdf['rights_holder'] = 'Chưa xác nhận chủ thể quyền số.'
    pdf['bibliography'] = {
        'title': 'Giáo trình Pháp luật đại cương', 'year': 2023, 'isbn': '978-604-73-9848-5',
        'publisher': 'Nhà xuất bản Đại học Quốc gia Thành phố Hồ Chí Minh',
        'institution': 'Trường Đại học Sư phạm Kỹ thuật Thành phố Hồ Chí Minh',
        'editor_roles': {'chủ biên': ['Nguyễn Thị Tuyết Mai', 'Nguyễn Minh Thu',
                                    'Võ Thị Mỹ Hương', 'Nguyễn Thị Tuyết Nga']},
        'dut_approval': 'UNKNOWN'}
    p18_keys, f_keys = article_keys['P18'], article_keys['F-STATUTES']
    overlap = None
    if set(by_id[name]['pin_status'] for name in ('P18', 'F-STATUTES')) == {'VERIFIED'}:
        overlap = dict(shared=len(p18_keys & f_keys), seed_only=len(f_keys - p18_keys),
                       p18_only=len(p18_keys - f_keys))
    return {'owner': '03', 'as_of': at_utc, 'plan_manifest_sha256': PLAN_SHA,
            'foundation_sha': F_SHA, 'cpu_only': True, 'sources': sources,
            'right_actions': list(ACTIONS), 'right_decision_statuses': [r.value for r in RightsStatus],
            'evidence': evidence, 'statute_key_overlap': overlap, 'sqlite_version': sqlite3.sqlite_version,
            'quarantine': [
                {'source_id': row['source_id'], 'scope': 'all' if row['pin_status'] == 'QUARANTINED'
                 else 'content_training_cloud_distribution', 'reason': row.get('reason', row['purpose'])}
                for row in sources
                if row['pin_status'] == 'QUARANTINED'
                or row['classification'] in {'private_ocr', 'private_pdf', 'rubric_reference'}],
            'omitted': ['DB tài khoản', 'đề kín', 'dữ liệu sinh viên', '15K',
                        'checkpoint, cấu hình và kết quả huấn luyện cũ', 'đề hoặc barem DUT chưa rõ quyền']}


def _atomic(path: Path, data: bytes, *, replace: bool = False) -> None:
    safe_source(path, existing=False)
    temporary = path.parent / ('_' + uuid4().hex + '.tmp')
    try:
        with temporary.open('xb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if replace:
            os.replace(temporary, path)
        else:
            temporary.rename(path)
    finally:
        temporary.unlink(missing_ok=True)


def render_report(audit: dict) -> str:
    rows = []
    for row in audit['sources']:
        counts = ', '.join(f'{label} {count:,}' for label, count in row.get('counts', {}).items())
        rights = ', '.join(f"{action} {item['status']}" for action, item in row['rights'].items())
        cells = (row['source_id'], row['pin_status'], counts or 'Theo hồ sơ',
                 row['purpose'], rights, row.get('sha256', row['expected_sha256']))
        rows.append(''.join(f'<td>{escape(str(value))}</td>' for value in cells))
    body = ''.join(f'<tr>{row}</tr>' for row in rows)
    overlap = audit['statute_key_overlap']
    summary = ('Chưa đủ kho đã xác minh để so khóa.' if overlap is None else
               f"{overlap['shared']} khóa trùng giữa P18 và F. F bổ sung {overlap['seed_only']} khóa. "
               "Kiểm theo mã văn bản và số điều. Đối chiếu nội dung và hiệu lực thuộc K06.")
    return f"""<!doctype html>
<html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>VietLawAssist V3.0 · Kiểm kê nguồn K01</title>
<style>
body{{font:1rem/1.55 system-ui,sans-serif;color:#162932;background:#f5f6f2;max-width:90rem;margin:auto;padding:1.1rem}}
h1,h2{{line-height:1.2}}table{{border-collapse:collapse;background:white;width:100%;text-align:left}}
th,td{{border:1px solid #a9b9b9;padding:.55rem;vertical-align:top}}th{{background:#dbeae3}}
td:last-child,code{{overflow-wrap:anywhere}}td:last-child{{font: .86rem/1.35 monospace}}
@media(max-width:54rem){{.table{{overflow-x:auto}}table{{min-width:48rem}}}}
</style>
<h1>VietLawAssist V3.0 · Kiểm kê nguồn K01</h1>
<p>Đo trên CPU tại {escape(audit['as_of'])}. SQLite {escape(audit['sqlite_version'])}.
Xem phạm vi từng quyền và hồ sơ SHA tại <a href="inventory-rights.json">sổ quyền</a>.</p>
<h2>Kho nguồn đã quan sát</h2>
<p>{summary}</p>
<div class="table" role="region" aria-label="Danh sách nguồn K01" tabindex="0">
<table><thead><tr><th>Nguồn</th><th>Kiểm byte</th><th>Số liệu</th><th>Phạm vi</th>
<th>Trạng thái quyền</th><th>SHA-256</th></tr></thead><tbody>{body}</tbody></table></div>
<h2>Giới hạn đo</h2>
<p>Số liệu SQLite lấy bằng URI <code>mode=ro&amp;immutable=1</code> với
<code>quick_check</code> và <code>foreign_key_check</code>. Số đếm và quyền đọc OCR
chỉ áp dụng cho metadata. Nhãn nguồn kế thừa chờ duyệt chuyên môn. Quyền ALLOWED
trong bảng chỉ áp dụng cho scope ghi trong sổ quyền, hiện chưa có chứng cứ cho
huấn luyện V3 của các nguồn này. Bản PDF mang trạng thái EVIDENCE_ONLY.</p>
<h2>Phạm vi pilot</h2>
<p>K01 kiểm nguồn. Chất lượng nội dung, độ phủ tám dạng, kết quả kiểm duyệt hai người,
độ dài token và số đếm theo split đang chờ bằng chứng của các nhiệm vụ kế tiếp.
Chưa có gói V1 để đo hoặc bàn giao.</p>
<h2>Tái lập</h2>
<code>py -3.11 -B -m research.v3.knowledge.inventory --vla &lt;đường dẫn gốc VietLaw V3&gt;
--foundation &lt;đường dẫn foundation&gt; --inspect</code>
</html>
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--vla', type=Path, required=True)
    parser.add_argument('--foundation', type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--inspect', action='store_true')
    mode.add_argument('--write', action='store_true')
    args = parser.parse_args()
    audit = audit_sources(args.vla, args.foundation, datetime.now(timezone.utc).isoformat())
    failures = [row['source_id'] for row in audit['sources']
                if row['required_for_intake'] and row['pin_status'] != 'VERIFIED']
    print(json.dumps({'observed': len(audit['sources']), 'unavailable_required': failures,
                      'statute_key_overlap': audit['statute_key_overlap'],
                      'sqlite_version': audit['sqlite_version']}, ensure_ascii=False))
    if args.write:
        owner = args.vla / '03-knowledge'
        safe_source(owner, existing=False)
        payload = (json.dumps(audit, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode('utf-8')
        _atomic(owner / 'inventory-rights.json', payload)
        _atomic(owner / 'DATA-INVENTORY.json', payload, replace=True)
        _atomic(owner / 'REPORT.html', render_report(audit).encode('utf-8'))
    return int(bool(failures))


if __name__ == '__main__':
    raise SystemExit(main())

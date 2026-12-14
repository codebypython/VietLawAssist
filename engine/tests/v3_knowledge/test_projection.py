"""Open admission tests on disposable metadata and invented strings."""
from datetime import date
import sqlite3

import pytest

from research.v3.knowledge import academic, legal


def test_projection_rejects_fts_duplication():
    with sqlite3.connect(":memory:") as db:
        db.executescript("""
          create table article_version(id,source_id,law_code,article_number,title);
          create table document(source_id,law_code,title);
          insert into document values('S','A','Law');
          insert into article_version values('a','S','A','1','one'),('b','S','A','2','two');
          create virtual table catalogue_fts using fts5(article_id unindexed,law_code,article_number,
                                                       law_title,article_title);
          insert into catalogue_fts values('a','A','1','Law','one'),('b','A','2','Law','two');
        """)
        assert legal.verify_projection(db)==2
        db.execute("update catalogue_fts set article_title='wrong' where article_id='a'")
        with pytest.raises(ValueError):
            legal.verify_projection(db)
        db.execute("update catalogue_fts set article_id='a',article_number='1',article_title='one'")
        with pytest.raises(ValueError):
            legal.verify_projection(db)


def test_null_ocr_coordinates_and_unlinked_provenance():
    with sqlite3.connect(":memory:") as db:
        db.executescript("""
            create table pages(pdf,printed,width,height);
            insert into pages values(1,null,100,100);
            create table provenance(chunk_id);
            insert into provenance values('A');
            create table spans(chunk_id,pdf,printed,first_line,last_line,x0,y0,x1,y1);
            insert into spans values('A',1,null,1,2,0,0,100,100);
        """)
        db.set_authorizer(academic.metadata_authorizer)
        assert not any(academic.span_errors(db).values())
        db.set_authorizer(None)
        for column in ("first_line","last_line","x0","x1","y0","y1"):
            db.execute("savepoint change")
            db.execute(f"update spans set {column}=null")
            assert academic.span_errors(db)["invalid_span"]==1
            db.execute("rollback to change")
            db.execute("release change")
        db.execute("insert into provenance values('unmapped')")
        assert academic.span_errors(db)["orphan_provenance"]==1


def test_date_must_be_explicit_civil_day():
    link=dict(relation="teaching_reference",status="VERIFIED",effective_from="20210101",
              effective_to="2025-05-05")
    assert not academic.link_as_of(link,date(2025,5,4),verified=lambda _:True)
    link.update(effective_from="2021-01-01",effective_to="")
    assert not academic.link_as_of(link,date(2025,5,4),verified=lambda _:True)


def test_bare_permission_flags_are_not_grants():
    assert not academic.metadata_permitted(dict(id="unknown",rights={"read":"ALLOWED","store":"ALLOWED"}))


def test_non_indexable_sources(tmp_path):
    for i,rights in enumerate([{},{"read":"ALLOWED","store":"ALLOWED"},{"read":"ALLOWED","store":"DENIED"},
                               {"read":"UNKNOWN","store":"ALLOWED"}]):
        row=dict(id="E",sha256="a"*64,revision="test",source_type="academic",review="PENDING",rights=rights)
        payload=dict(source=[row],edition=[],page=[],node=[],edge=[],law=[],note=[])
        with pytest.raises(ValueError):
            academic.build_catalog(tmp_path/f"bad{i}.db",payload)
    row.update(source_type="rubric",rights={k:dict(status="ALLOWED",scope=["inventory_metadata"],
               evidence_ids=["synthetic-scope"]) for k in ("read","store")})
    payload["node"]=[dict(id="A",kind="concept",source_id="E",key="topic",title="test",
                          locator="/x",row_sha256="b"*64)]
    with pytest.raises(ValueError):
        academic.build_catalog(tmp_path/"rubric.db",payload)


def test_no_mutable_verifier_or_iterator_can_switch_contents(tmp_path):
    item=dict(id="synthetic",review="APPROVED",origin="original_study",review_receipt="e"*64,
              definition="Alpha",illustration="Beta",counterexample="Gamma",study_guidance="Delta")
    out=tmp_path/"safe.db"
    def modify(record):
        record["definition"]="injected"
        return True
    with pytest.raises(ValueError):
        academic.build_release_index(out,[dict(item)],verified=modify)
    assert not out.exists()
    academic.build_release_index(out,iter([item]),verified=lambda record:record==item)
    with academic.open_catalog(out) as db:
        assert db.execute("select definition from study").fetchall()[0][0]=="Alpha"


def test_edition_identity_and_duplicate_mapping():
    loc=dict(edition_id="E",pdf_sha256="a"*64,pdf=1,printed=None,source_type="academic",review="APPROVED")
    ed=dict(id="E",source_id="book",pdf_sha256="a"*64,page_count=1)
    page=dict(edition_id="E",pdf=1,printed=None,folio="absent",width=80,height=80)
    data=dict(edition=[ed],source=[dict(id="book",source_type="academic")],page=[page])
    def check(entry):
        return academic.check_citation(entry,data,confirmed=lambda _:True)["level"]
    assert check(dict(loc,source_id="another"))=="none"
    assert check(dict(loc,source_type="original_study"))=="none"
    data["page"].append(dict(page))
    assert check(loc)=="none"
    data["page"].pop()
    ed.update(page_count=0)
    assert check(loc)=="none"

"""Offline K07 crosswalk from the pinned 015–017 evidence. Emits metadata only."""

from collections import Counter, defaultdict
from dataclasses import asdict
import os
from pathlib import Path

from . import academic_routes, admission, legal
from .academic_crosswalk import canonical_target
from .inventory import static_db
from .recovery import PLAN, checked_path, digest, git, load_json, publish, require


ADMISSION = "evidence/admission-015/audit.json"
AUTHORITY = "evidence/authority-016/audit.json"
SOURCES = "evidence/sources-017/audit.json"
CHECKPOINT = "evidence/checkpoint-017.json"
SUBSPANS = "evidence/subspans-003/audit.json"
OFFICIAL = "evidence/official-recheck/official-evidence.json"
NOTES = "drafts/academic/notes.json"
REVISED = "drafts/coordination-005/index.json"
PINS = {
    ADMISSION: "4cbcf02f800db9a23124166588112f9aaf385eaeef5181847f5a3f39aea6fa25",
    AUTHORITY: "815d152b878b748285378477a4566bc11d4ea53a4ed3b4e27f69ada602bcb95f",
    SOURCES: "252ba115d219e45110c1877b401c29b1efd8e6916ead3d9d8c60148f10fc1e0d",
    CHECKPOINT: "8d4b20aa8ff99a7dae23e79bdd6f14c74b37680492e0a610d0bbad86d7c1f4db",
    SUBSPANS: "e947b05f0ce9cfc46e278e40b30f8a560e6e36050123891dba6b86ebe01d80ff",
    OFFICIAL: "3741bedac8367cf1b5e49a7377c1c7feff438665e58f4278309109f86b6a0ff5",
    NOTES: academic_routes.PINS[NOTES],
    REVISED: academic_routes.PINS[REVISED],
}
CLOSED = dict(human_verified=False, citation_allowed=False, train=False, release_eligible=False)
MATCH = "MATCH_NFC_WHITESPACE"
TONE = "DIFF_TONE_PLACEMENT_ONLY"
KNOWN_DIFFS = {"DIFF_CONTENT", "DIFF_TRAILING_CLAUSE_OMITTED", "MISSING_CANDIDATE_SPAN", TONE}


def pinned(home, name):
    path = checked_path(home, name)
    require(digest(path) == PINS[name], f"changed K07 input: {name}")
    return load_json(path)


def check_checkpoint(home, workspace, checkpoint):
    base = home.parent
    plan = checked_path(base, "02-planning/PLAN-MANIFEST.json")
    ownership = load_json(checked_path(base, "02-planning/OWNERSHIP.json"))
    branch = ownership["branches"]["03"]
    require(home.name == "03-knowledge" and checkpoint["owner"] == "03"
            and checkpoint["plan"] == PLAN == digest(plan)
            and workspace.resolve() == Path(branch["worktree"]).resolve()
            and checkpoint["branch"] == branch["ref"] == git(workspace, "branch", "--show-current")
            and git(workspace, "merge-base", checkpoint["head"], "HEAD") == checkpoint["head"],
            "wrong K07 workspace, plan or checkpoint")
    captured = {row["path"]: row["sha256"] for row in checkpoint["files"]}
    require(captured["03-knowledge/" + SOURCES] == PINS[SOURCES], "checkpoint source binding")


def reconstruct_edges(home, pin):
    """Read only relationship metadata from the sealed K07 SQLite file."""
    with static_db(checked_path(home, "academic-snapshot/academic.sqlite"), pin) as (db, _):
        hints = db.execute("""
            SELECT e.from_id,e.target,e.evidence_sha256,n.row_sha256
            FROM academic_law_edge e JOIN node n ON n.id=e.from_id
            WHERE e.relation='teaching_reference' AND e.status='PENDING'
            ORDER BY e.from_id,e.target
        """).fetchall()
        drafts = db.execute("""
            SELECT note_id,target FROM draft_law_reference WHERE status='PENDING'
            ORDER BY note_id,target
        """).fetchall()
        note_refs = db.execute("""
            SELECT note_id,node_id FROM draft_node_reference ORDER BY note_id,node_id
        """).fetchall()
    require(len(hints) == 85 and len(drafts) == 11
            and all(evidence == node for _, _, evidence, node in hints), "K07 edge drift")
    return {(origin, target) for origin, target, _, _ in hints}, set(drafts), set(note_refs)


def extent_metadata(binding, article):
    citation = binding.citation
    require(article["source_locator"] == binding.locator
            and article["structure"] != "AMBIGUOUS_STRUCTURE", "unverifiable local extent")
    raw = article["raw"]
    excerpt = admission._excerpt(binding, raw)
    prefix = legal.normal(raw[:binding.start])
    normalized = legal.normal(raw)
    normalized_excerpt = legal.normal(excerpt)
    start = len(prefix) + bool(prefix)
    end = start + len(normalized_excerpt)
    joined_prefix = f"{prefix} " if prefix else ""
    offsets = [start, end] if normalized[:end] == joined_prefix + normalized_excerpt else None
    return {
        "version": citation.edition_id,
        "binding": admission._seal(asdict(binding)),
        "span": citation.span_sha256,
        "normalized_sha256": binding.normalized_digest,
        "file_sha256": citation.file_sha256,
        "article_sha256": binding.article_digest,
        "locator": binding.locator,
        "scope": citation.scope,
        "path": list(citation.path),
        "start_cp": binding.start,
        "end_cp": binding.end,
        "normalized_article_sha256": admission._hash(normalized),
        "normalized_unit_offsets": offsets,
        "extent_verified": True,
    }


def exact_bindings(home, pin, targets):
    """Reparse local K06 originals and verify every selected structural extent."""
    with static_db(checked_path(home, "legal-snapshot/legal.sqlite"), pin) as (db, _):
        bindings = admission.bindings(db)
    left, right, _ = legal.compare(home.parent)
    originals = {row["id"]: row for source in (left, right)
                 for row in source.articles.values()}
    catalog = defaultdict(dict)
    for binding in bindings.values():
        citation = binding.citation
        target = ":".join((citation.source_id, *citation.path[1::2]))
        if target in targets:
            name = citation.edition_id.split(":", 1)[0]
            require(name not in catalog[target], f"ambiguous edition at {target}")
            catalog[target][name] = extent_metadata(binding, originals[citation.edition_id])
    return catalog


def baseline_references(home):
    public = pinned(home, OFFICIAL)
    subspans = pinned(home, SUBSPANS)
    article_rows = {f"{row['code']}:{row['article']}": row for row in public["rows"]}
    result = {}
    for row in subspans["rows"]:
        target = row["target"]
        law, number, _, _ = canonical_target(target)
        article = article_rows.get(f"{law}:{number}", {})
        official = row["official"]
        if official is None:
            continue
        record = dict(evidence=SUBSPANS, source=subspans["sources"][law], official=official,
                      locator=article.get("location"),
                      coordinate_system="normalized official article, half-open codepoints",
                      comparisons={x["source_id"]: x["comparison"] for x in row["comparisons"]},
                      candidate_sha256={x["source_id"]: x["normalized_sha256"]
                                        for x in row["comparisons"]})
        require(result.setdefault(target, record) == record, f"ambiguous official unit: {target}")
    for target, row in article_rows.items():
        if target in result or not row["official_normalized_sha256"]:
            continue
        source = row["official_source"]
        source_meta = public["official_html"].get(source) or public["official_pdf"].get(source)
        require(source_meta is not None, "unbound public source")
        comparisons = row["comparisons"]
        result[target] = dict(
            evidence=OFFICIAL, source=source_meta, locator=row["location"],
            official={"sha256": row["official_normalized_sha256"]},
            coordinate_system="official article locator and normalized digest",
            comparisons={name: item["comparison"] for name, item in comparisons.items()},
            candidate_sha256={name: item["sha256"] for name, item in comparisons.items()},
        )
    return result


def transition_limits(older, newer):
    transition = newer["transition"]
    probes = transition["probes"]
    require(len(transition["units"]) == 17 and len(probes) == 66
            and all(not any(row[name] for name in CLOSED) for row in probes),
            "changed transition boundary record")
    # Report the decision predicates, with ranges for the transition points most
    # relevant to the age note. Probe days are synthetic regression inputs.
    dates = transition["dates"]
    return {
        "evidence": SOURCES,
        "official_pdf_sha256": transition["amendment_source"]["sha256"],
        "order_date": dates["order_date"],
        "adopted": dates["adopted"],
        "gazette_date": dates["gazette_date"],
        "units_checked": len(transition["units"]),
        "probes_checked": len(probes),
        "unit_offsets": {key: transition["units"][key] for key in ("5:c", "6:a", "6:b")},
        "conditional_instruments": older["penal"]["amendments"]["transitions"],
        "probe_days_are_legal_applicability": False,
    }


def priority_references(older, newer, baseline):
    result = {}
    for row in older["civil"]["rows"]:
        target = row["target"]
        public = baseline[target]
        source = older["civil"]["source"]
        location = row["location"]
        require(source["fragment_sha256"] == public["source"]["fragment_sha256"]
                and location["article_sha256"] == public["official"]["article_sha256"]
                and row["alignment"] == TONE, f"changed BLDS witness: {target}")
        result[target] = dict(
            public, evidence=AUTHORITY, source=source, locator=location["location"],
            changed_units=[dict(id=unit["id"], clause=unit["clause"], point=unit["point"],
                                p18_sha256=unit["p18_sha256"], proof=unit["proof"])
                           for unit in row["units"] if unit["change"] != "CONTROL"],
            control_units=row["controls"])
        result[target]["comparisons"] = {"F-STATUTES": MATCH, "P18": TONE}
        result[target]["candidate_sha256"] = {
            "F-STATUTES": row["delta"]["new_sha256"], "P18": row["delta"]["old_sha256"],
        }
    for row in older["penal"]["rows"]:
        target = row["target"]
        official = row["official_span"]
        if official is None:
            continue
        result[target] = dict(
            evidence=AUTHORITY, source=older["penal"]["source_provenance"]["official_pdf"],
            official={"sha256": official["normalized_sha256"], "start_cp": official["start_cp"],
                      "end_cp": official["end_cp"], "article_sha256": row["official_article_sha256"]},
            locator=row["official_locator"], receipt_basis=official["basis"],
            coordinate_system="normalized official article, half-open codepoints",
            comparisons={name: x["status"] for name, x in row["comparisons"].items()},
            candidate_sha256={name: (x["span"] or {}).get("normalized_sha256")
                              for name, x in row["comparisons"].items()},
        )
    grouped = newer["penal"]
    whole = result[grouped["scope"]]
    require(grouped["official_pdf"]["sha256"] == whole["source"]["sha256"]
            and grouped["article"]["normalized_body_sha256"] == whole["official"]["article_sha256"],
            "Article 14 edition changed between receipts")
    require([row["target"] for row in grouped["rows"]] == ["BLHS2015:14:1", "BLHS2015:14:2",
                                                           "BLHS2015:14:3"], "Article 14 scope")
    previous_end = -1
    for row in grouped["rows"]:
        target = row["target"]
        official = row["official"]
        require(official["article_sha256"] == whole["official"]["article_sha256"]
                and 0 <= official["start_cp"] == previous_end + 1 < official["end_cp"]
                <= grouped["article"]["normalized_body_codepoints"], "Article 14 clause range")
        previous_end = official["end_cp"]
        result[target] = dict(
            evidence=SOURCES, source=grouped["official_pdf"], official=official,
            locator=grouped["locator"], coordinate_system=grouped["coordinate_system"],
            prior_evidence=AUTHORITY, prior_gap="MISSING_OFFICIAL_SPAN",
            comparisons={name: x["status"] for name, x in row["comparisons"].items()},
            candidate_sha256={name: (x["candidate"] or {}).get("normalized_sha256")
                              for name, x in row["comparisons"].items()},
        )
    require(previous_end == grouped["article"]["normalized_body_codepoints"], "Article 14 coverage")
    return result


def classify(comparisons):
    statuses = set(comparisons.values())
    if "DIFF_CONTENT" in statuses:
        return "MATERIAL_TEXT_REVIEW"
    if statuses & {"DIFF_TRAILING_CLAUSE_OMITTED", "MISSING_CANDIDATE_SPAN"}:
        return "INCOMPLETE_CANDIDATE"
    if TONE in statuses:
        return "ORTHOGRAPHIC_REVIEW"
    if MATCH in statuses:
        return "OFFICIAL_TEXT_ALIGNED"
    return "OFFICIAL_MATCH_UNRESOLVED"


def bound_reference(target, witness, candidates):
    """Use official hashes only on the exact target, with an edition-specific result."""
    if witness is None:
        return dict(evidence=None, classification="OFFICIAL_MATCH_UNRESOLVED",
                    comparisons={name: "MISSING_OFFICIAL_SPAN" for name in candidates})
    comparisons = {}
    for name in sorted(set(witness["comparisons"]) | candidates.keys()):
        candidate = candidates.get(name)
        reported = witness["comparisons"].get(name, "MISSING_OFFICIAL_COMPARISON")
        pinned_candidate = witness["candidate_sha256"].get(name)
        if candidate is None:
            require(pinned_candidate is None, f"missing candidate for pinned witness: {target}/{name}")
            comparisons[name] = reported
        elif candidate["normalized_sha256"] == witness["official"]["sha256"]:
            require(reported not in KNOWN_DIFFS, f"official hash contradicts witness: {target}/{name}")
            comparisons[name] = MATCH
        elif candidate["normalized_sha256"] == pinned_candidate and reported in KNOWN_DIFFS:
            comparisons[name] = reported
        else:
            comparisons[name] = "EXACT_NORMALIZATION_NOT_RECONCILED"
    return dict(witness, comparisons=comparisons, classification=classify(comparisons))


def derive_subspan(witness, candidates):
    """Project a verified label into an identical normalized article."""
    if witness is None:
        return None
    digest = witness["official"]["sha256"]
    confirmed = {
        name: (candidate["normalized_unit_offsets"], candidate["normalized_sha256"])
        for name, candidate in candidates.items()
        if candidate["normalized_article_sha256"] == digest
        and candidate["normalized_unit_offsets"] is not None
        and len(candidate["path"]) > 2
    }
    if not confirmed:
        return None
    (start, end), unit_digest = next(iter(confirmed.values()))
    require(all(value == ([start, end], unit_digest) for value in confirmed.values()),
            "inconsistent label within identical normalized article")
    return dict(
        witness, receipt_basis="DERIVED_FROM_MATCHING_NORMALIZED_ARTICLE",
        official={"start_cp": start, "end_cp": end, "sha256": unit_digest, "article_sha256": digest},
        coordinate_system="normalized article, half-open codepoints",
        comparisons={name: MATCH for name in confirmed},
        candidate_sha256={name: unit_digest for name in confirmed},
    )


def note_status(home, links, references, drafts, refs, priority):
    draft = {row["id"]: row for row in pinned(home, NOTES)["notes"]}
    revised = {row["id"]: row for row in pinned(home, REVISED)["academic"]}
    require(tuple(draft) == tuple(revised) == academic_routes.NOTE_IDS, "K07 draft inventory")
    require(drafts == {(key, target) for key, row in draft.items() for target in row["legal_refs"]}
            and refs == {(key, origin) for key, row in draft.items() for origin in row["metadata_refs"]},
            "independent K07 draft links differ")
    result = {}
    for key, row in draft.items():
        require(row["review"] == "PENDING" and row["review_receipt"] is None
                and row["training_permission"] == "UNKNOWN"
                and revised[key]["status"] == "PENDING_HUMAN_REVIEW"
                and revised[key]["training_permission"] == "UNKNOWN", f"draft gate: {key}")
        direct = sorted(target for owner, target in drafts if owner == key)
        indirect = sorted({link["target"] for link in links
                           if key in link["downstream_notes"] and link["origin"] != key})
        result[key] = dict(
            status="PENDING_HUMAN_REVIEW", training_permission="UNKNOWN",
            direct_targets=direct, indirect_targets=indirect,
            direct_priority_targets=sorted(priority.intersection(direct)),
            indirect_priority_targets=sorted(priority.intersection(indirect)),
            revised_targets=[dict(target=target, classification=references[target]["classification"])
                             for target in academic_routes.REVISED_REFS[key]],
            review_scope="NO_NEW_016_017_SOURCE_IMPACT",
        )
    result["AC-05"].update(
        review_scope="DIRECT_INCOMPLETE_CANDIDATE_AND_TIME_APPLICABILITY",
        relevant_unlinked_exact_units=["BLHS2015:9:1", "BLHS2015:9:2"],
        date_and_scope_required=True,
    )
    result["AC-06"].update(
        review_scope="INDIRECT_ORTHOGRAPHIC_ONLY",
        direct_clause_controls=["BLDS2015:21:2", "BLDS2015:21:4"],
        date_and_scope_required=True,
    )
    return result


def verify(home, workspace):
    """Rebuild evidence-018/academic/audit.json without network access or writes."""
    home, workspace = Path(home), Path(workspace)
    old, authority, sources, checkpoint = (pinned(home, name)
                                           for name in (ADMISSION, AUTHORITY, SOURCES, CHECKPOINT))
    check_checkpoint(home, workspace, checkpoint)
    require(authority["pins"][ADMISSION] == PINS[ADMISSION]
            and all(not row.get(key, False) for row in (old, authority, *sources.values())
                    for key in CLOSED), "input admission gate")
    inputs = old["inputs"]
    hints, drafts, refs = reconstruct_edges(home, inputs["academic-snapshot/academic.sqlite"])
    pairs = hints | drafts
    recorded = {(row["origin"], row["target"]): row for row in old["links"]}
    require(len(recorded) == len(pairs) == len(old["links"]) == 96 and recorded.keys() == pairs,
            "admission-015 edges differ from independent K07 reconstruction")
    baseline = baseline_references(home)
    priority = priority_references(authority, sources, baseline)
    revised_targets = {target for targets in academic_routes.REVISED_REFS.values() for target in targets}
    resolved_targets = {target for _, target in pairs} | priority.keys() | revised_targets
    catalog = exact_bindings(home, inputs["legal-snapshot/legal.sqlite"], resolved_targets)
    for target in sorted(revised_targets - baseline.keys() - priority.keys()):
        law, number, clause, _ = canonical_target(target)
        if clause is not None:
            baseline[target] = derive_subspan(baseline.get(f"{law}:{number}"), catalog[target])
    resolved = {target: bound_reference(target, priority.get(target, baseline.get(target)), catalog[target])
                for target in sorted(resolved_targets)}
    changed = set(old["review_order"])
    require(len(changed) == 16 and changed <= priority.keys(), "priority link inventory")
    forwards, reverse = defaultdict(list), defaultdict(list)
    links = []
    for origin, target in sorted(pairs):
        prior = recorded[origin, target]
        downstream = sorted(note for note, node in refs if node == origin)
        require(prior["eligible"] is False and prior["downstream_notes"] == downstream,
                "changed link gate or downstream anchor")
        candidates = list(catalog[target].values())
        require([{k: item[k] for k in ("version", "binding", "span")} for item in candidates]
                == prior["candidates"], f"changed admission candidate pair: {origin}/{target}")
        forwards[origin].append(target)
        reverse[target].append(origin)
        outcome = resolved[target]
        links.append(dict(origin=origin, target=target, unit=prior["unit"],
                          downstream_notes=downstream, candidates=candidates,
                          classification=outcome["classification"], evidence=outcome["evidence"],
                          comparisons=outcome["comparisons"], issues=prior["issues"],
                          citation_allowed=False))
    require(dict(reverse) == old["reverse"], "reverse edge mismatch")
    checked = sum(len(link["candidates"]) for link in links)
    require(len(reverse) == 93 and checked == 182, "candidate coverage changed")
    notes = note_status(home, links, resolved, drafts, refs, changed)
    direct = {target for _, target in pairs}
    priorities = {target: dict(resolved[target], academic_origins=reverse.get(target, []),
                               linked_in_admission=target in direct)
                  for target in sorted(priority)}
    witnesses = {}
    for target, row in resolved.items():
        if row["evidence"] is not None:
            witnesses[target] = dict(
                evidence=row["evidence"], locator=row["locator"], official=row["official"],
                source={key: row["source"][key] for key in ("url", "sha256", "edition")
                        if key in row["source"]},
                receipt_basis=row.get("receipt_basis"), coordinate_system=row["coordinate_system"],
            )
    time = transition_limits(authority, sources)
    labor = sources["labor"]
    require(labor["article_id"].split(":", 1)[1] not in reverse, "labor linkage changed")
    return dict(
        owner="03", status="PENDING_REVIEW", plan_sha256=PLAN, checkpoint_head=checkpoint["head"],
        inputs={**PINS, **inputs}, gates=CLOSED,
        counts=dict(links=len(links), targets=len(reverse), checked_local_bindings=checked,
                    official_witness_links=sum(link["evidence"] is not None for link in links),
                    findings=dict(sorted(Counter(link["classification"] for link in links).items())),
                    admitted=0),
        links=links, by_academic_origin=dict(forwards), by_legal_target=dict(sorted(reverse.items())),
        notes=notes, target_witnesses=witnesses, priority_targets=priorities, time_limits=time,
        unrelated_source=dict(
            target=labor["article_id"], evidence=SOURCES, status=labor["status"],
            missing_clauses=labor["body"]["missing_clauses"], academic_origins=[],
        ),
        limits=[
            "Local extents replayed from sealed statutory originals. Public-source extents rely on pinned receipts.",
            "Derived clause offsets require a matching article digest and independently parsed local labels.",
            "Derived coordinates describe the normalized body and carry no separate publisher paragraph capture.",
            "Text alignment does not determine temporal applicability, source rights or human review.",
            "K07 metadata only. No OCR, private cases, answers or source text used or exported.",
        ],
    )


if __name__ == "__main__":
    owner = Path(os.environ["VLA_K05_HOME"])
    publish(owner / "evidence/evidence-018/academic/audit.json", verify(owner, Path.cwd()))

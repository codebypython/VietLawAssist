"""Opt-in clarification of a child relationship or debt in an inheritance exercise."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from VietLawAssist_Cloud_V2.backend.session_store import SessionStore
from VietLawAssist_Cloud_V2.backend.study_scope import classify_strict_scope, debt_scope_reply
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import (
    IncompleteLegalFacts,
    SymbolicReply,
    _DEBT_SCOPE_FIELD,
    _ESTATE_CASH_CLAUSE,
    _ESTATE_CASH_SEPARATOR,
    _ESTATE_LABEL_FIRST_ITEM,
    _INHERITANCE_AMOUNT_LABELS,
    _NET_MONEY,
    _PARENT_CHILDREN,
    _PERSON,
    _STATUS_TERMS,
    _expand_legal_text,
    _normalize_estate_amount_order,
    _parse_vnd_amount,
    _stated_cash_amount,
)
from VietLawAssist_Cloud_V2.contracts.solver_models import HeirStatus, InheritanceCaseState
from VietLawAssist_Cloud_V2.data.text_norm import normalize_nfc


_TARGET = re.compile(rf"quan hệ giữa (?P<name>{_PERSON}) và người để lại di sản")
_DECEASED = re.compile(
    rf"(?i:\b(?:ông|bà|anh|chị)\s+)(?P<name>{_PERSON})\s+(?i:(?:đã\s+)?(?:qua đời|chết|mất))(?!\s+(?i:trước|cùng))"
)
_ANSWER = re.compile(
    rf"(?:(?i:bổ sung)\s*:\s*)?(?P<name>{_PERSON})\s+(?i:là)\s+"
    rf"(?P<relation>(?i:con(?:\s+(?:trai|gái|ruột|đẻ|nuôi))?))\s+(?i:của)\s+"
    rf"(?:(?i:ông|bà|anh|chị)\s+)?(?P<deceased>{_PERSON})\s*[.!]?"
)
_ROLE_STATEMENT = re.compile(
    rf"(?:(?i:bổ sung)\s*:\s*)?(?:{_PERSON})\s+(?i:là\s+(?:con|cháu|vợ|chồng|cha|bố|mẹ))\b"
)
_REVERSED_ASSET = re.compile(
    r"(?P<start>^|[.;]\s*)(?P<amount>\d+(?:[.,]\d+)*\s*"
    r"(?:tỷ|triệu|nghìn|ngàn|đồng|đ)(?:\s+đồng)?)\s+là\s+"
    r"(?P<label>tài sản (?:riêng|chung))(?=\s*(?:[.;!?]|$))",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class PendingCase:
    case_user_turn_id: int
    assistant_turn_id: int
    original_query: str
    missing_name: str | None


@dataclass(frozen=True)
class FollowUpPlan:
    query: str
    case: PendingCase | None = None
    name: str | None = None
    rejection: SymbolicReply | None = None
    debt_kind: str | None = None


def normalize_explicit_assets(query: str) -> str:
    """Reorder a standalone amount statement while preserving its label and value."""
    return _REVERSED_ASSET.sub(
        lambda m: f"{m['start']}{m['label']} {m['amount']}", normalize_nfc(query)
    )


def _clarification(field: str) -> SymbolicReply:
    missing = IncompleteLegalFacts(field)
    return SymbolicReply("clarification", str(missing), missing_fields=missing.fields)


def clarify_representation_timing(reply: SymbolicReply, query: str) -> SymbolicReply:
    if reply.missing_fields != ("quan hệ và trạng thái pháp lý của từng người thừa kế trong biểu mẫu kiểm chứng",):
        return reply
    for group in _PARENT_CHILDREN.finditer(normalize_nfc(query)):
        parent = group["parent"]
        when = re.search(
            rf"\b{re.escape(parent)}\s+(?:đã\s+)?(?:chết|mất|qua đời)\s+(?:trước|sau|cùng)\b",
            query, re.IGNORECASE,
        )
        if when is None:
            return _clarification(
                f"thời điểm {parent} qua đời so với thời điểm mở thừa kế, hoặc xác nhận {parent} còn sống lúc đó. "
                "Vui lòng gửi lại đề đầy đủ cho trường hợp thừa kế thế vị"
            )
    return reply


def _mentions(query: str, name: str) -> list[re.Match]:
    return list(re.finditer(rf"\bcháu\s+{re.escape(name)}(?![\w-])", query, re.IGNORECASE))


def _has_single_unspecified_mention(query: str, name: str) -> bool:
    occurrences = re.findall(rf"(?<![\w-]){re.escape(name)}(?![\w-])", query, re.IGNORECASE)
    return len(occurrences) == 1 and len(_mentions(query, name)) == 1


def _pending_case(store: SessionStore, session_id: str) -> PendingCase | None:
    recent = store.get_recent_turns(session_id, limit=2)
    if len(recent) != 2:
        return None
    assistant, preceding = recent
    if assistant["role"] != "assistant" or preceding["role"] != "user":
        return None
    try:
        trace = json.loads(assistant["telemetry_json"] or "{}")
    except json.JSONDecodeError:
        return None
    if not isinstance(trace, dict) or trace.get("outcome") != "clarification":
        return None
    marker = trace.get("inheritance_pending")
    if (
        not isinstance(marker, dict) or marker.get("reply_to_user_turn_id") != preceding["id"]
        or type(marker.get("case_user_turn_id")) is not int
        or not isinstance(marker.get("missing_name"), str)
    ):
        return None
    case_turn = store.get_user_turn(session_id, marker["case_user_turn_id"])
    if case_turn is None or case_turn["id"] > preceding["id"]:
        return None
    return PendingCase(
        case_turn["id"], assistant["id"], case_turn["content"], marker["missing_name"],
    )


_UNCLASSIFIED_DEBT = re.compile(
    rf"(?:^|[,.;]|\bvà)\s*(?P<label>(?:khoản\s+)?nợ)\s+{_NET_MONEY}(?=\s*(?:[,.;!?]|\bvà\b|$))",
    re.IGNORECASE,
)


def _debt_plan(store: SessionStore, session_id: str, query: str, supplied: re.Match) -> FollowUpPlan:
    # The original release stored the clarification in telemetry without a child marker.
    # Never reconstruct the case from client messages or search older conversations.
    reject = FollowUpPlan(query, rejection=_clarification(
        "đề bài đầy đủ trong phiên này, gồm số tiền, người có nghĩa vụ và loại nợ"
    ))
    recent = store.get_recent_turns(session_id, limit=2)
    if len(recent) != 2:
        return reject
    assistant, user = recent
    if (assistant["role"], user["role"]) != ("assistant", "user") or any(
        row["mode"] != "CIVIL_INHERIT" for row in recent
    ):
        return reject
    try:
        trace = json.loads(assistant["telemetry_json"] or "{}")
        provenance = json.loads(assistant["provenance_json"] or "{}")
    except (ValueError, TypeError):
        return reject
    if (
        not isinstance(trace, dict) or not isinstance(provenance, dict)
        or provenance.get("user_turn_id") != user["id"]
        or trace.get("outcome") != "clarification"
        or trace.get("extraction_missing_fields") != [_DEBT_SCOPE_FIELD]
        or classify_strict_scope(user["content"]).kind != "default"
    ):
        return reject

    base = _normalize_estate_amount_order(_expand_legal_text(user["content"]))
    owners = list(_DECEASED.finditer(base))
    debt = _UNCLASSIFIED_DEBT.search(base)
    if len(owners) != 1 or debt is None or len(re.findall(r"\bnợ\b", base, re.I)) != 1:
        return reject
    owner = owners[0]
    # A list headed by a different person is not a debt of the deceased.
    # Accept only a self-contained list, never an arbitrary prose suffix.
    sentence = re.split(r"[.!?](?=\s|$)|[;\n]", base[:debt.end()])[-1]
    clause = _ESTATE_CASH_CLAUSE.fullmatch(sentence)
    if not clause or (clause["owner"] and clause["owner"].casefold() != owner["name"].casefold()):
        return reject
    if not all(_ESTATE_LABEL_FIRST_ITEM.fullmatch(item.strip())
               for item in _ESTATE_CASH_SEPARATOR.split(clause["items"])):
        return reject
    if supplied["owner"] and supplied["owner"].casefold() != owner["name"].casefold():
        return reject
    if supplied["title"] and supplied["title"].casefold() != owner[0].split()[0].casefold():
        return reject
    try:
        if supplied["number"] and _stated_cash_amount(supplied) != _stated_cash_amount(debt):
            return reject
    except IncompleteLegalFacts:
        return reject
    kind = supplied["kind"].casefold()
    start, end = debt.span("label")
    amended = base[:start] + "nợ " + kind + base[end:]
    case = PendingCase(user["id"], assistant["id"], user["content"], None)
    return FollowUpPlan(amended, case, debt_kind=kind)


def plan_follow_up(store: SessionStore, session_id: str, query: str, action: str) -> FollowUpPlan:
    clean = normalize_nfc(query).strip()
    if action == "new":
        return FollowUpPlan(query)
    if supplied_debt := debt_scope_reply(clean):
        return _debt_plan(store, session_id, query, supplied_debt)
    if action != "continue" and not (
        _ROLE_STATEMENT.match(clean) or re.match(r"\bbổ sung\s*:", clean, re.IGNORECASE)
    ):
        return FollowUpPlan(query)
    pending = _pending_case(store, session_id)
    if pending is None:
        if action == "continue":
            return FollowUpPlan(query, rejection=_clarification("đề bài đầy đủ trong phiên này"))
        return FollowUpPlan(query)

    # Match the entire user supplement. Do not drop extra facts, instructions or changes.
    supplied = _ANSWER.fullmatch(clean)
    people = {m["name"] for m in _DECEASED.finditer(normalize_nfc(pending.original_query))}
    expected = next(iter(people)) if len(people) == 1 else None
    if supplied is None:
        return FollowUpPlan(query, pending, rejection=_clarification(
            f"{pending.missing_name} có phải con của người mất không. "
            "Phiên thử chỉ tiếp tục quan hệ con trực tiếp. Gửi toàn bộ đề nếu cần đổi dữ kiện hoặc xét thế vị"
        ))
    if (
        supplied["name"].casefold() != pending.missing_name.casefold() or expected is None
        or supplied["deceased"].casefold() != expected.casefold()
    ):
        subject = expected or "người để lại di sản trong đề"
        return FollowUpPlan(query, pending, rejection=_clarification(
            f"quan hệ giữa {pending.missing_name} và {subject} trong đúng bài đang làm"
        ))
    base = normalize_explicit_assets(pending.original_query)
    old_mentions = _mentions(base, pending.missing_name)
    if not _has_single_unspecified_mention(base, pending.missing_name):
        return FollowUpPlan(query, pending, rejection=_clarification(
            "đề đầy đủ với từng người hưởng được xác định bằng tên và quan hệ"
        ))
    lo, hi = old_mentions[0].span()
    inserted = f"{supplied['relation'].lower()} {pending.missing_name}"
    fixed = base[:lo] + inserted + base[hi:]
    return FollowUpPlan(fixed, pending, pending.missing_name)


def pending_marker(
    *, reply: SymbolicReply | None, plan: FollowUpPlan, user_turn_id: int, original_query: str,
) -> dict | None:
    if reply is None or reply.source != "clarification":
        return None
    if plan.case is not None:
        if plan.rejection is None:
            # A valid single amendment has been consumed. Ask for the full case if another field is missing.
            return None
        return {
            "case_user_turn_id": plan.case.case_user_turn_id,
            "reply_to_user_turn_id": user_turn_id,
            "missing_name": plan.case.missing_name,
        }
    if len(reply.missing_fields) != 1:
        return None
    target = _TARGET.fullmatch(reply.missing_fields[0])
    query = normalize_nfc(original_query)
    if (
        target is None or not _has_single_unspecified_mention(query, target["name"])
        or not re.search(r"\bkhông(?:\s+có|\s+để lại|\s+lập)?\s+di chúc\b", query, re.IGNORECASE)
        or _PARENT_CHILDREN.search(query) or _STATUS_TERMS.search(query)
    ):
        return None
    return {"case_user_turn_id": user_turn_id, "reply_to_user_turn_id": user_turn_id, "missing_name": target["name"]}


def continuation_sources(
    state: InheritanceCaseState, plan: FollowUpPlan, user_turn_id: int,
) -> dict:
    assert plan.case is not None and (plan.name or plan.debt_kind)
    case_id = plan.case.case_user_turn_id
    original = _expand_legal_text(normalize_explicit_assets(plan.case.original_query))
    if plan.debt_kind:
        original = plan.query
    amount_keys = {
        "tai_san_chung_vnd": "tai_san_chung",
        "tai_san_rieng_vnd": "tai_san_rieng",
        "no_chung_vo_chong_vnd": "no_chung",
        "no_rieng_vnd": "nghia_vu_tai_san",
        "chi_phi_mai_tang_vnd": "mai_tang",
    }
    slots = {
        field: {"turn_id": case_id, "kind": "user_fact"}
        if _parse_vnd_amount(original, _INHERITANCE_AMOUNT_LABELS[key]) is not None
        else {"turn_id": None, "kind": "solver_default_zero"}
        for field, key in amount_keys.items()
    }
    if plan.debt_kind:
        debt_slot = "no_rieng_vnd" if plan.debt_kind == "riêng" else "no_chung_vo_chong_vnd"
        slots[debt_slot]["scope_turn_id"] = user_turn_id
    if state.stated_net_estate_vnd is not None:
        slots = {field: {"turn_id": None, "kind": "not_used_stated_net"} for field in amount_keys}
        slots["stated_net_estate_vnd"] = {"turn_id": case_id, "kind": "user_fact"}
    slots["deceased_name"] = {"turn_id": case_id, "kind": "user_fact"}
    slots["has_valid_will"] = {"turn_id": case_id, "kind": "user_fact"}
    slots["spouse_name"] = (
        {"turn_id": case_id, "kind": "user_fact"} if state.spouse_name
        else {"turn_id": None, "kind": "solver_default"}
    )
    has_joint_amount = state.tai_san_chung_vnd or state.no_chung_vo_chong_vnd
    slots["joint_share_rule"] = {
        "turn_id": None,
        "kind": "solver_equal_spouse_shares" if state.spouse_name and has_joint_amount else "not_applicable",
    }
    return {
        "case_user_turn_id": case_id,
        "reply_user_turn_id": user_turn_id,
        "clarification_turn_id": plan.case.assistant_turn_id,
        "slot_sources": slots,
        "heir_sources": [
            {
                "heir_id": heir.id, "name_turn_id": case_id,
                "relation_turn_id": user_turn_id if plan.name and heir.name.casefold() == plan.name.casefold() else case_id,
                "age_turn_id": case_id if heir.age is not None else None,
                "status_turn_id": case_id if heir.status != HeirStatus.ALIVE else None,
                "default_status": "ALIVE" if heir.status == HeirStatus.ALIVE else None,
            }
            for heir in state.heirs
        ],
    }

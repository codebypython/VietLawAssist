"""Ground known study concepts in reviewed source material before generating prose."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from datetime import date
from functools import cache
from itertools import zip_longest
from pathlib import Path

from VietLawAssist_Cloud_V2.backend.study_theory import (
    TheoryApplication,
    inspect_grounded_state_application,
    inspect_theory_application,
)
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


_CATALOG_PATH = Path(__file__).resolve().parents[1] / "data" / "study_concepts.json"
_SUPPORTED_MODES = frozenset({"GENERAL_THEORY", "FREE_CHAT", "COMPARE", "EXPLAIN"})
_COMPARE_VERB = r"(?:so sanh|phan biet|doi chieu)"
_COMPARE = (
    rf"(?:{_COMPARE_VERB}|(?:neu|chi ra|trinh bay) (?:cac )?"
    r"diem giong(?: nhau)? va (?:diem )?khac(?: nhau)?)"
)
_AXIS_INTRO = (
    r"(?:(?:xet )?ve(?: (?:mat|(?:cac )?(?:khia canh|tieu chi)))?"
    r"|(?:xet )?theo(?: (?:cac )?tieu chi)?|tren cac phuong dien)"
)
_EXPLAIN = r"(?:giai thich|trinh bay|neu|dinh nghia|khai niem|the nao la)"
_LAW = r"(?:blds|bo luat dan su|blhs|bo luat hinh su)"
_EDITION = (
    rf"(?:{_LAW}(?: nam)? 2015(?: da)?(?: sua doi(?: bo sung)?(?: nam)? (?:2017|2025))?"
    r"|hien phap(?: nam)? 2013)"
)
_BASIS = (
    rf"(?:theo|dua vao|dua tren|can cu|dat trong) (?:(?:dieu \d{{1,3}} )?{_EDITION}"
    r"|(?:ly luan|giao trinh|kien thuc) (?:pldc|phap luat dai cuong))"
)
_POLITE = r"(?:(?:hay|vui long)(?: cho toi)? )?"
_EXAMPLE_REQUEST = r"(?:va |dong thoi )?(?:cho|neu|lay) (?:mot )?"
_EXAMPLE = rf"{_EXAMPLE_REQUEST}vi du(?: minh hoa)?(?: ngan)?(?: o muc minh hoa)?"
_CAPACITY_EXAMPLE = (
    rf"(?:{_EXAMPLE}|{_EXAMPLE_REQUEST}truong hop(?: minh hoa)?)"
    r"(?: (?:cho thay|minh hoa(?: cho)?) (?:viec )?(?:van )?co quyen(?: dan su)?"
    r" (?:nhung|ma) (?:van )?(?:chua|khong)(?: the)? tu(?: minh)?"
    r" (?:xac lap(?: va thuc hien)?|thuc hien) giao dich(?: dan su)?)?"
)
_COUNTEREXAMPLE = rf"{_EXAMPLE_REQUEST}phan vi du(?: ngan)?"
_SIGNATURE_CLAIM = (
    r"(?:(?:mot ben|mot nguoi|co nguoi|co y kien)"
    r" (?:cho rang|lap luan rang|chi ra rang|khang dinh(?: rang)?|noi(?: rang)?) )?"
    r"(?:chi (?:can|vi) |neu |khi )?chu ky(?: (?:trong|tren) (?:hop dong|van ban|giao dich(?: dan su)?))?"
    r"(?: la)?(?: co)? (?:that|xac thuc) (?:nen|thi|du de ket luan)"
    r" (?:hop dong|giao dich(?: dan su)?)(?: chac chan| duong nhien| tu dong)? (?:co hieu luc|hop phap)"
)
_VALIDITY_REQUEST = (
    rf"{_POLITE}{_EXPLAIN} (?:(?:nhung gi|dieu gi) can kiem tra(?: them)?"
    r"|(?:can )?kiem tra (?:nhung gi|dieu kien nao)|(?:cac )?dieu kien(?: co hieu luc)?)"
    r" (?:theo|can cu|dua vao)"
)
_CRIMINAL_EXAMPLE_SCOPE = r"(?: khong can mo ta cach pham toi)?"
_COMPENSATION = re.compile(r"\bboi thuong thiet hai\b")
_ABSENCE_OF_CONTRACT = re.compile(
    r"\b(?:khong|chua)(?: tung)? (?:co|ky(?: ket)?|giao ket) (?:(?:mot|bat ky) )?hop dong\b"
    r"(?! (?:moi|khac|phu|thu hai|thu ba)\b)"
)
_CONTEXT_MAX_CHARS = 2800
_DATE = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b")
_EVENT_YEAR = re.compile(r"\b(?:vao|xay ra|tai thoi diem|lap|ky|giao ket) nam ((?:19|20)\d{2})\b")
_FOREIGN_LAW = re.compile(
    r"\b(?:theo|can cu|dua vao) (?:phap luat|bo luat dan su|bo luat hinh su|hien phap)"
    r" (?:cua )?(?:nuoc ngoai|"
    r"trung quoc|thai lan|nhat ban|duc|phap(?! ly)|anh(?! huong)|hoa ky|my|"
    r"campuchia|lao|singapore|han quoc|nga|uc|canada|an do|indonesia|malaysia|"
    r"philippines|new zealand|tay ban nha|bi|ha lan|y)\b"
)
_SEVERAL_OBLIGATION = re.compile(
    r"\b(?:moi|tung) (?:nguoi|ben|thanh vien|chu the|ca nhan) "
    r"(?:chi )?(?:chiu|tra|thanh toan|thuc hien|phai (?:tra|thuc hien)) "
    r"(?:(?:mot |dung )?phan (?:nghia vu )?(?:rieng|cua (?:ho|minh))|(?:khoan|suat) rieng)\b"
)
# Classroom setups can select a sourced illustration. Only complete, neutral
# setups qualify, so additional facts about a dispute stay with the caller.
_LEASE_ITEMS = (
    "tài sản", "mặt bằng", "nhà", "nhà ở", "căn hộ", "văn phòng", "kho", "kho hàng",
    "nhà kho", "nhà xưởng", "phòng", "phòng trọ", "xe", "xe máy", "ô tô", "thiết bị", "dụng cụ",
)
_CREDITORS = ("bên có quyền", "bên cho thuê", "chủ cửa hàng", "bên bán", "chủ nợ")
_RISK_ACTORS = ("người quản lý", "người vận hành", "người thực hiện", "chủ thể", "một người")
_LEASE_LABELS = {normalize_for_search(item): f"thuê {item}" for item in _LEASE_ITEMS}
_CREDITOR_LABELS = {normalize_for_search(role): role for role in _CREDITORS}
_RISK_LABELS = {normalize_for_search(role): role for role in _RISK_ACTORS}
_LEASE_SETUP = re.compile(
    rf"{_POLITE}(?:dat minh vao|xet|minh hoa bang) (?:mot )?(?:truong hop|tinh huong) "
    rf"(?:chuan bi|du kien|sap) (?:ky(?: ket)?|giao ket) hop dong thue (?P<item>{'|'.join(_LEASE_LABELS)})"
)
_PAYMENT_SETUP = re.compile(
    r"(?:nhieu|hai|ba|bon|nam|sau|[2-9]) (?:nguoi|ben|thanh vien|ca nhan)"
    r"(?: (?:trong|cua) (?:mot )?nhom(?: hoc tap| sinh vien| lam do an)?)?"
    r" (?:cung )?(?:co nghia vu|phai) (?:tra|thanh toan) (?:chi phi|tien|khoan tien)"
    r"(?: (?:thue|mua) (?:tai san|thiet bi|dung cu|mat bang|phuong tien|hang hoa))?"
    rf" cho (?P<creditor>{'|'.join(_CREDITOR_LABELS)})"
)
_PAYMENT_OPTION = (
    rf"(?:(?:neu|khi) )?(?:(?:cac ben )?thoa thuan )?(?:ho )?"
    rf"(?:{_SEVERAL_OBLIGATION.pattern}|(?:co )?nghia vu (?:dan su )?(?:rieng re|lien doi))"
)
_PAYMENT_COMPARE = re.compile(
    rf"{_POLITE}{_COMPARE_VERB} (?P<first>{_PAYMENT_OPTION})"
    rf" (?:va|voi|so voi) (?P<second>{_PAYMENT_OPTION})(?: {_BASIS})?"
)
_PAYMENT_QUESTIONS = re.compile(
    rf"{_POLITE}(?:(?P<creditor>{'|'.join(_CREDITOR_LABELS)}) )?(?:duoc|co the) (?:doi|yeu cau) ai"
    r"(?: (?:va )?(?:neu|khi) mot nguoi (?:da )?(?:tra het|tra toan bo)"
    r"(?: (?:trong )?truong hop lien doi)? (?:thi sao|co quyen gi))?"
)
_RISK_SETUP = re.compile(
    r"(?:(?:trong|tai) (?:gio|buoi) (?:on|on tap|hoc) (?:pldc|phap luat dai cuong) )?"
    r"(?:(?:hai|nhieu|cac) (?:sinh vien|hoc vien|nguoi) (?:deu )?(?:neu|dat ra) )?"
    rf"(?:gia dinh|gia su) (?:ve )?(?P<actor>{'|'.join(_RISK_LABELS)}) (?:da )?thay truoc"
    r" (?:nguy co|kha nang) (?:may moc|thiet bi)(?: cua minh)?"
    r" (?:co the )?gay (?:thiet hai|thuong tich)(?: cho nguoi khac)?"
)
_RISK_INTERPRETATIONS = (
    rf"{_POLITE}(?:neu|trinh bay) hai cach (?:dien giai|mo ta) thai do doi voi hau qua"
    r"(?: moi cach (?:tuong ung|minh hoa) mot (?:dang )?loi)?"
)
_SENTENCES = re.compile(r"[.!?\n]+")
_STUDY_INTENT = re.compile(
    rf"\b(?:{_COMPARE}|{_EXPLAIN}|tai sao|vi sao|nhu the nao|y nghia|la gi|he qua|hau qua|gioi han)\b"
)


@dataclass(frozen=True)
class Reference:
    source: str
    article: int | None
    clause: int | None = None


@dataclass(frozen=True)
class Concept:
    key: str
    family: str
    term: str
    aliases: tuple[str, ...]
    cells: tuple[str, ...]
    refs: tuple[Reference, ...]
    example: str
    caution: str = ""


@dataclass(frozen=True)
class StudySource:
    label: str
    law: str | None = None
    effective_from: date | None = None
    unit_code: str | None = None


@dataclass(frozen=True)
class Family:
    common: str
    axes: tuple[str, ...]
    axis_aliases: tuple[str, ...] = ()
    pair_introductions: dict[frozenset[str], str] = field(default_factory=dict)


@dataclass(frozen=True)
class Catalog:
    sources: dict[str, StudySource]
    families: dict[str, Family]
    aliases: dict[str, Concept]
    concepts: dict[str, Concept]
    illustrations: dict[str, dict[str, str]]
    match: re.Pattern[str]


@cache
def _catalog() -> Catalog:
    raw = json.loads(_CATALOG_PATH.read_text(encoding="utf-8"))
    if raw["schema_version"] != 1:
        raise ValueError("Unsupported concept catalog version")
    sources = {
        key: StudySource(
            source["label"],
            source.get("law"),
            date.fromisoformat(source["effective_from"]) if source.get("effective_from") else None,
            source.get("unit_code"),
        )
        for key, source in raw["sources"].items()
    }
    families = {
        key: Family(
            family["common"],
            tuple(family["axes"]),
            tuple(family.get("axis_aliases", ())),
            {frozenset(pair["concepts"]): pair["introduction"] for pair in family.get("pairs", ())},
        )
        for key, family in raw["families"].items()
    }
    aliases: dict[str, Concept] = {}
    concepts: dict[str, Concept] = {}
    for item in raw["concepts"]:
        concept = Concept(
            key=item["key"],
            family=item["family"],
            term=item["term"],
            aliases=tuple(item.get("aliases", ())),
            cells=tuple(item["cells"]),
            refs=tuple(Reference(*ref) for ref in item["refs"]),
            example=item["example"],
            caution=item.get("caution", ""),
        )
        if (
            concept.key in concepts
            or len(concept.cells) != len(families[concept.family].axes)
            or not all(concept.cells)
            or not concept.refs or not all(ref.source in sources for ref in concept.refs)
            or not concept.example
        ):
            raise ValueError(f"Incomplete or duplicated study concept {concept.key}")
        concepts[concept.key] = concept
        for phrase in (concept.term, *concept.aliases):
            alias = normalize_for_search(phrase)
            if not alias or (alias in aliases and aliases[alias] != concept):
                raise ValueError(f"Ambiguous study concept alias {phrase!r}")
            aliases[alias] = concept
    alternatives = "|".join(re.escape(alias) for alias in sorted(aliases, key=lambda a: (-len(a), a)))
    match = re.compile(rf"\b(?:{alternatives})\b")
    return Catalog(sources, families, aliases, concepts, raw.get("illustrations", {}), match)


@dataclass(frozen=True)
class Mention:
    concept: Concept
    start: int
    end: int


def _mentions(question: str) -> list[Mention]:
    catalog = _catalog()
    return [
        Mention(catalog.aliases[match.group()], match.start(), match.end())
        for match in catalog.match.finditer(question)
    ]


def _compatible(question: str, normalized: str, concepts: list[Concept]) -> bool:
    """Check explicitly requested statutes and dates before giving pinned rules."""
    if _FOREIGN_LAW.search(normalized):
        return False
    keys = {ref.source for concept in concepts for ref in concept.refs}
    sources = [_catalog().sources[key] for key in keys]
    laws = {source.law for source in sources if source.law}
    parsed = parse_legal_query(question)
    mentioned_laws = set(parsed.mentioned_laws)
    # The parser also maps generic VBQPPL to its 2015 law alias. In curriculum
    # questions, only an explicit Ban hành citation specifies that law.
    if not re.search(r"\b(?:luat |ban hanh )?(?:ban hanh (?:van ban quy pham phap luat|vbqppl)|80 2015 qh13|64 2025 qh15)\b", normalized):
        mentioned_laws.discard("VBQPPL2015")
    if parsed.historical_laws or parsed.out_of_corpus_law_mentioned or mentioned_laws - laws:
        return False
    civil = r"\b(?:blds|bo luat dan su)\b"
    criminal = r"\b(?:blhs|bo luat hinh su)\b"
    constitution = r"\bhien phap\b"
    for pattern, law, edition in (
        (civil, "BLDS2015", "2015"),
        (criminal, "BLHS2015", "2015"),
        (constitution, "HP2013", "2013"),
    ):
        if re.search(pattern, normalized) and law not in laws:
            return False
        if any(year != edition for year in re.findall(pattern + r"(?: nam)? (\d{4})\b", normalized)):
            return False
    if "BLDS2015" in laws and re.search(civil + r"(?: nam)?(?: 2015)?(?: da)? sua doi", normalized):
        return False
    if "BLHS2015" in laws and any(
        revision not in {"2017", "2025"}
        for revision in re.findall(r"\bsua doi(?: bo sung)?(?: nam)? (\d{4})\b", normalized)
    ):
        return False
    refs = [ref for concept in concepts for ref in concept.refs]
    for requested in parsed.citations:
        if not any(
            ref.article == requested.article_number
            and (requested.clause_number is None or ref.clause == requested.clause_number)
            and (requested.law_code is None or requested.law_code == _catalog().sources[ref.source].law)
            for ref in refs
        ):
            return False
    for day, month, year in _DATE.findall(question):
        try:
            when = date(int(year), int(month), int(day))
        except ValueError:
            return False
        if any(source.effective_from and when < source.effective_from for source in sources):
            return False
    for year in _EVENT_YEAR.findall(normalized):
        if any(source.effective_from and int(year) < source.effective_from.year for source in sources):
            return False
    if laws and re.search(r"\b(?:van ban cu|bo luat cu|luat cu|truoc khi (?:luat|bo luat))\b", normalized):
        return False
    return True


def _citation(ref: Reference, catalogs: Catalog) -> str:
    source = catalogs.sources[ref.source].label
    if ref.article is None:
        return source
    prefix = f"Khoản {ref.clause} " if ref.clause is not None else ""
    return f"{prefix}Điều {ref.article} {source}"


def _citations(concept: Concept, catalogs: Catalog) -> str:
    return ", ".join(dict.fromkeys(_citation(ref, catalogs) for ref in concept.refs))


def _render_card(concept: Concept, catalogs: Catalog) -> str:
    family = catalogs.families[concept.family]
    lines = [f"**{concept.term}**", ""]
    lines.extend(f"- **{axis}**. {cell}" for axis, cell in zip(family.axes, concept.cells, strict=True))
    if concept.caution:
        lines.append(f"- **Lưu ý**. {concept.caution}")
    lines.extend((f"- **Ví dụ**. {concept.example}", f"- **Căn cứ**. {_citations(concept, catalogs)}."))
    return "\n".join(lines)


@dataclass(frozen=True)
class ComparisonIllustration:
    kind: str
    subject: str


def _render_comparison(
    concepts: list[Concept], catalogs: Catalog, illustration: ComparisonIllustration | None = None,
    *, axes: tuple[int, ...] | None = None,
) -> str:
    family = catalogs.families[concepts[0].family]

    def row(cells: list[str]) -> str:
        return "| " + " | ".join(cells) + " |"

    keys = frozenset(concept.key for concept in concepts)
    introduction = family.pair_introductions.get(keys, family.common)
    lines = [
        f"**Điểm chung**. {introduction}",
        "",
        row(["Tiêu chí", *(concept.term for concept in concepts)]),
        "|" + "---|" * (len(concepts) + 1),
    ]
    for i in axes if axes is not None else range(len(family.axes)):
        lines.append(row([family.axes[i], *(concept.cells[i] for concept in concepts)]))
    lines.append(row(["Căn cứ", *(_citations(concept, catalogs) for concept in concepts)]))
    for concept in concepts:
        example = concept.example
        if illustration is not None:
            template = catalogs.illustrations[illustration.kind][concept.key]
            example = template.format(subject=illustration.subject)
        lines.extend(("", f"- **Ví dụ** — {concept.term}. {example}"))
        if concept.caution:
            lines.append(f"- **Lưu ý** — {concept.term}. {concept.caution}")
    return "\n".join(lines)


def _basis_and_example(example: str = _EXAMPLE) -> str:
    """The legal basis may precede or follow the request for an illustration."""
    return rf"(?:(?:{_BASIS})(?: {example})?|(?:{example})(?: {_BASIS})?)"


def _compare_tail(tail: str, family: Family, family_key: str, example: str = _EXAMPLE) -> bool:
    if family_key == "criminalStages":
        example += _CRIMINAL_EXAMPLE_SCOPE
    elif family_key == "capacity":
        example = _CAPACITY_EXAMPLE
    modifiers = _basis_and_example(example)
    if not tail or re.fullmatch(modifiers, tail):
        return True
    topics = "|".join(
        re.escape(normalize_for_search(axis))
        for axis in sorted((*family.axes, *family.axis_aliases), key=len, reverse=True)
    )
    topic = rf"(?:{topics})"
    introduction = rf"(?:{_AXIS_INTRO} |{_POLITE}{_COMPARE_VERB} (?:{_AXIS_INTRO} )?)?"
    additional_topic = rf" (?:(?:va|cung nhu) )?(?:{_AXIS_INTRO} )?{topic}"
    return bool(re.fullmatch(
        rf"(?:{_BASIS} )?{introduction}{topic}(?:{additional_topic})*(?: {modifiers})?",
        tail,
    ))


def _match_comparison(
    normalized: str, mentions: list[Mention], catalog: Catalog, example: str = _EXAMPLE,
) -> list[Concept]:
    if not 2 <= len(mentions) <= 4:
        return []
    concepts = [mention.concept for mention in mentions]
    left = concepts[0]
    family = catalog.families[left.family]
    keys = frozenset(concept.key for concept in concepts)
    prefix = normalized[:mentions[0].start].strip()
    joins = [normalized[a.end:b.start].strip() for a, b in zip(mentions, mentions[1:])]
    connectors = {"va", "voi", "so voi", "cung"}
    if (
        len(keys) == len(concepts) and all(concept.family == left.family for concept in concepts)
        and (not family.pair_introductions or keys in family.pair_introductions)
        and re.fullmatch(rf"(?:{_BASIS} )?{_POLITE}{_COMPARE}(?: giua)?", prefix)
        and joins[-1] in connectors and all(join in connectors or not join for join in joins[:-1])
        and _compare_tail(normalized[mentions[-1].end:].strip(), family, left.family, example)
    ):
        return concepts
    return []



_CIVIL_BASIS = r"(?:blds|bo luat dan su)(?: nam)? 2015"
_DEFINITION_BASIS = re.compile(
    rf"theo (?:(?:khoan (?P<clause>[1-9]\d?) )?dieu (?P<number>[1-9]\d{{0,2}}) )?{_CIVIL_BASIS}"
)
_DEFINITION_REQUEST = re.compile(
    r"(?:(?:hay |vui long )?(?:(?:neu|trinh bay|cho biet) )?(?:khai niem(?: cua)?|dinh nghia|the nao la) "
    r"(?P<term>.+)|(?P<subject>.+) la gi)"
)


def verified_civil_source(doc) -> bool:
    return (
        doc.doc_type == "article" and doc.law_code == "BLDS2015"
        and doc.doc_id == f"BLDS2015_D{doc.article_number}" and doc.exact_match
        and doc.is_active and not doc.deprecation_warning and doc.effective_date == "2017-01-01"
        and doc.verification_status == "verified_official" and doc.source_doc == "91/2015/QH13"
        and bool(doc.verification_source)
    )


def civil_definition(question, store):
    """Quote only a complete definition under its exact BLDS heading, never a case or example."""
    if not question or len(question) > 320 or re.search(r"[.!?]\s*\S|[\n;:/]", question.strip()):
        return None
    text = normalize_for_search(question)
    basis = _DEFINITION_BASIS.search(text)
    if basis:
        if basis.start() == 0:
            text = text[basis.end():].strip()
        elif basis.end() == len(text):
            text = text[:basis.start()].strip()
        else:
            return None
    request = _DEFINITION_REQUEST.fullmatch(text)
    if not request:
        return None
    term = request["term"] or request["subject"]
    number = store.civil_definition_number(term)
    if not number or (basis and basis["number"] and int(basis["number"]) != number):
        return None
    docs = store.exact_article_lookup("BLDS2015", number)
    if len(docs) != 1 or not verified_civil_source(docs[0]):
        return None
    doc = docs[0]
    title = re.sub(r"^Điều \d+\. (?:Khái niệm )?", "", doc.title)
    if normalize_for_search(title) != term:
        return None
    definition = doc.content.strip()
    citation = f"Điều {number} BLDS 2015"
    if definition.startswith("1. "):
        if basis and basis["clause"] not in (None, "1"):
            return None
        definition = re.split(r"\n\s*2\.\s+", definition[3:], maxsplit=1)[0].strip()
        clause = store.get_clause_by_id(f"{doc.doc_id}_K1")
        if not clause or clause.article_id != doc.doc_id or clause.clause_number != 1:
            return None
        body = re.sub(r"^\[[^\]]+\]\s*", "", clause.content)
        if " ".join(body.split()) != " ".join(definition.split()):
            return None
        citation = "Khoản 1 " + citation
    elif basis and basis["clause"]:
        return None
    if (
        not normalize_for_search(definition).startswith((term + " la ", term + " bao gom "))
        or not definition.endswith(".") or len(definition) > 800
        or re.search(r"[\n\[\]<>|]", definition)
    ):
        return None
    return f"**{title}**\n\n{definition}\n\n**Căn cứ**. {citation}.", (("BLDS2015", number),)


def civil_comparison(question: str):
    """Recognize a bounded two-term comparison, verifying each attached citation in order."""
    if not question or len(question) > 420 or re.search(r"[.!?]\s*\S|[\n;:/]", question.strip()):
        return None
    normalized = normalize_for_search(question)
    mentions = _mentions(normalized)
    if len(mentions) != 2:
        return None
    a, b = mentions
    terms = [a.concept, b.concept]
    catalog = _catalog()
    if (
        a.concept == b.concept or a.concept.family != b.concept.family
        or any(ref.source != "civil" for c in terms for ref in c.refs)
        or not _compatible(question, normalized, terms)
    ):
        return None
    family = catalog.families[a.concept.family]
    if family.pair_introductions and frozenset(c.key for c in terms) not in family.pair_introductions:
        return None
    prefix = normalized[:a.start].strip()
    join = normalized[a.end:b.start].strip()
    tail = normalized[b.end:].strip()
    first, second = (c.refs[0].article for c in terms)
    if join.startswith("dieu "):
        if not join.startswith(f"dieu {first} ") or not tail.startswith(f"dieu {second} "):
            return None
        join = join.removeprefix(f"dieu {first} ")
        tail = tail.removeprefix(f"dieu {second} ")
    adjacent = join in {"va", "voi", "so voi", "cung"}
    basis = rf"theo (?:dieu {first} va dieu {second} )?{_CIVIL_BASIS}"
    tail = re.sub(rf"(?:^| ){basis}$", "", tail)
    suffix = (
        adjacent and re.fullmatch(r"(?:khac nhau|giong va khac nhau) (?:nhu the nao|o dau|o diem nao)|co gi giong va khac nhau", tail)
        or join in {"khac", "khac voi"} and tail in {"the nao", "nhu the nao", "o diem nao", "o dau"}
    )
    if re.fullmatch(rf"(?:{basis} )?{_POLITE}{_COMPARE}(?: giua)?", prefix) and adjacent:
        if tail not in {"", "theo ba tieu chi", "theo 3 tieu chi"}:
            return None
    elif not (suffix and (not prefix or re.fullmatch(basis, prefix))):
        return None
    axes = None
    if tail in {"theo ba tieu chi", "theo 3 tieu chi"}:
        if len(family.axes) < 3:
            return None
        axes = (0, 2, 3) if a.concept.family == "security" else (0, 1, 2)
    refs = tuple(dict.fromkeys(
        ("BLDS2015", r.article) for group in zip_longest(*(c.refs for c in terms))
        for r in group if r is not None
    ))
    return _render_comparison(terms, catalog, axes=axes), refs


def _payment_comparison(parts: list[str], catalog: Catalog) -> tuple[list[Concept], ComparisonIllustration] | None:
    if len(parts) != 3:
        return None
    payment = _PAYMENT_SETUP.fullmatch(parts[0])
    options = _PAYMENT_COMPARE.fullmatch(parts[1])
    questions = _PAYMENT_QUESTIONS.fullmatch(parts[2])
    if payment is None or options is None or questions is None:
        return None
    if questions["creditor"] not in {None, payment["creditor"], "ben co quyen", "chu no"}:
        return None
    keys = [
        "joint" if option.endswith("lien doi") else "several"
        for option in (options["first"], options["second"])
    ]
    kind = "sharedPayment"
    if set(keys) != set(catalog.illustrations.get(kind, {})):
        return None
    creditor = _CREDITOR_LABELS[payment["creditor"]].capitalize()
    return [catalog.concepts[key] for key in keys], ComparisonIllustration(kind, creditor)


def _applied_comparison(
    question: str, catalog: Catalog,
) -> tuple[list[Concept], ComparisonIllustration] | None:
    parts = [normalized for part in _SENTENCES.split(question) if (normalized := normalize_for_search(part))]
    if not 2 <= len(parts) <= 6:
        return None
    payment = _payment_comparison(parts, catalog)
    if payment:
        return payment
    for index, part in enumerate(parts):
        if lease := _LEASE_SETUP.fullmatch(part):
            illustration = ComparisonIllustration("prospectiveLease", _LEASE_LABELS[lease["item"]])
            example = _EXAMPLE
        elif index == 0 and (risk := _RISK_SETUP.fullmatch(part)):
            illustration = ComparisonIllustration("foreseenRisk", _RISK_LABELS[risk["actor"]])
            example = rf"(?:{_EXAMPLE}|{_RISK_INTERPRETATIONS})"
        else:
            continue
        request = " ".join((*parts[:index], *parts[index + 1:]))
        concepts = _match_comparison(request, _mentions(request), catalog, example)
        if concepts and {concept.key for concept in concepts} == set(catalog.illustrations.get(illustration.kind, {})):
            return concepts, illustration
    return None


@cache
def _application_notes() -> dict:
    return json.loads(_CATALOG_PATH.read_text(encoding="utf-8")).get("application_notes", {})


def _render_theory(application: TheoryApplication, concepts: list[Concept], catalog: Catalog) -> str:
    if not application.roles:
        # Enrich the answer to a concrete hypothetical without changing the
        # reference card used by general explanations and model prompts.
        concept = concepts[0]
        notes = _application_notes().get(concept.key)
        if notes:
            concept = replace(concept, cells=tuple(notes["cells"]), caution=notes["caution"])
        return f"{application.conclusion}\n\n{_render_card(concept, catalog)}"

    rule, decision = concepts
    norm_label, decision_label = application.roles
    lines = [
        application.conclusion,
        f"**{norm_label}** có nội dung của một văn bản quy phạm pháp luật. "
        f"{' '.join(rule.cells)}",
        f"**{decision_label}** là quyết định áp dụng pháp luật cá biệt. Quyết định dùng quy tắc của "
        f"**{norm_label}** để {application.decision_case}. "
        f"{' '.join(decision.cells)}",
        f"**Căn cứ**. {_citations(rule, catalog)}.",
    ]
    return "\n\n".join(lines)


def _qualified_theory_application(
    question: str, normalized: str, catalog: Catalog,
) -> tuple[TheoryApplication, list[Concept]] | None:
    application = inspect_theory_application(question, normalized)
    if application is None:
        return None
    concepts = [catalog.concepts[key] for key in application.concepts]
    return (application, concepts) if _compatible(question, normalized, concepts) else None


def theory_application_source(question: str, mode: str) -> str | None:
    """Identify the reviewed theory chunk required by the direct application."""
    if mode not in _SUPPORTED_MODES or not question or len(question) > 1600:
        return None
    catalog = _catalog()
    qualified = _qualified_theory_application(question, normalize_for_search(question), catalog)
    if qualified is None:
        return None
    _, concepts = qualified
    return _theory_course_unit(concepts, catalog)


def _theory_course_unit(concepts: list[Concept], catalog: Catalog) -> str | None:
    source_keys = {ref.source for concept in concepts for ref in concept.refs}
    if len(source_keys) == 1:
        return catalog.sources[source_keys.pop()].unit_code
    return None


def grounded_theory_answer(question: str, mode: str) -> tuple[str, str] | None:
    """Return an applied answer and the exact course unit the caller must verify."""
    if mode not in _SUPPORTED_MODES or not question or len(question) > 1600:
        return None
    application = inspect_grounded_state_application(question)
    if application is None:
        return None
    catalog = _catalog()
    concepts = [catalog.concepts[key] for key in application.concepts]
    source = _theory_course_unit(concepts, catalog)
    if not source:
        return None
    return f"{application.conclusion}\n\n**Căn cứ**. {_citations(concepts[0], catalog)}.", source


def answer_study_concept(question: str, mode: str) -> str | None:
    """Answer a self-contained concept question without assuming case facts."""
    if mode not in _SUPPORTED_MODES or not question or len(question) > 1600:
        return None
    normalized = normalize_for_search(question)
    catalog = _catalog()
    if qualified := _qualified_theory_application(question, normalized, catalog):
        return _render_theory(*qualified, catalog)
    if applied := _applied_comparison(question, catalog):
        concepts, illustration = applied
        if _compatible(question, normalized, concepts):
            return _render_comparison(concepts, catalog, illustration)

    mentions = _mentions(normalized)
    concepts = [mention.concept for mention in mentions]
    if not mentions or len(mentions) > 4 or not _compatible(question, normalized, concepts):
        return None
    first = mentions[0]
    left = first.concept
    prefix = normalized[:first.start].strip()
    tail = normalized[first.end:].strip()
    if len(set(concepts)) > 1:
        comparison = _match_comparison(normalized, mentions, catalog)
        return _render_comparison(comparison, catalog) if comparison else None

    explain_prefix = (
        rf"(?:{_BASIS} )?{_POLITE}{_EXPLAIN}"
        r"(?: ve| moi quan he giua| (?:khai niem|y nghia|noi dung)(?: cua)?(?: nguyen tac)?)?"
    )
    example = _EXAMPLE
    if left.key == "transactionValidity":
        # A generic argument about authentic signatures is a lesson in the rule.
        # Requiring the whole premise to match leaves actual disputes for the caller.
        explain_prefix = rf"(?:{explain_prefix}|{_SIGNATURE_CLAIM} {_VALIDITY_REQUEST})"
        example = rf"(?:{example}|{_COUNTEREXAMPLE})"
    modifiers = _basis_and_example(example)
    explanation = re.fullmatch(explain_prefix, prefix) and re.fullmatch(rf"(?:{modifiers})?", tail)
    question_form = not prefix and re.fullmatch(rf"la gi(?: {modifiers})?", tail)
    return _render_card(left, catalog) if explanation or question_form else None


def _context_concepts(question: str, mode: str) -> list[Concept]:
    if mode not in _SUPPORTED_MODES or not question or len(question) > 2500:
        return []
    normalized = normalize_for_search(question)
    if not _STUDY_INTENT.search(normalized):
        return []
    mentions = _mentions(normalized)
    concepts = list(dict.fromkeys(mention.concept for mention in mentions))
    compare = re.search(rf"\b{_COMPARE}\b", normalized)
    if not concepts and _COMPENSATION.search(normalized) and _ABSENCE_OF_CONTRACT.search(normalized):
        concepts = [_catalog().concepts["noncontractualCompensation"]]
    if compare and {concept.key for concept in concepts} == {"joint"}:
        own_share = _SEVERAL_OBLIGATION.search(normalized)
        if own_share is not None:
            several = _catalog().concepts["several"]
            linked = Mention(several, own_share.start(), own_share.end())
            mentions = sorted([*mentions, linked], key=lambda hit: hit.start)
            concepts = list(dict.fromkeys(mention.concept for mention in mentions))
    if not concepts or len(concepts) > 4 or not _compatible(question, normalized, concepts):
        return []
    if compare and len(concepts) < 2 and (not mentions or compare.start() < mentions[0].start):
        return []
    return concepts


def study_concept_context(question: str, mode: str) -> str | None:
    """Supply sourced concepts while leaving the case application to the caller."""
    concepts = _context_concepts(question, mode)
    if not concepts:
        return None
    catalog = _catalog()
    sections = []
    for concept in concepts:
        family = catalog.families[concept.family]
        sections.append(
            f"{concept.term} ({_citations(concept, catalog)})\n"
            + "\n".join(f"- {axis}. {cell}" for axis, cell in zip(family.axes, concept.cells, strict=True))
            + (f"\n- Lưu ý. {concept.caution}" if concept.caution else "")
        )
    context = "\n\n".join(sections)
    if len(context) > _CONTEXT_MAX_CHARS:
        return None

    # Keep hypothetical illustrations separate from facts in the learner's question.
    # Add them as a group so all sides of a comparison get the same treatment.
    examples = [
        f"- {concept.term}. {concept.example}"
        for concept in concepts
    ]
    illustrated = context + "\n\nVí dụ giả định để minh họa tiêu chí:\n" + "\n".join(examples)
    return illustrated if len(illustrated) <= _CONTEXT_MAX_CHARS else context


def study_concept_sources(question: str, mode: str) -> tuple[tuple[str, int], ...]:
    """Return statute references in concept order, with each primary article first."""
    concepts = _context_concepts(question, mode)
    catalog = _catalog()
    refs: dict[tuple[str, int], None] = {}
    # Interleave the sides so a limited evidence budget keeps both primary articles.
    for round_refs in zip_longest(*(concept.refs for concept in concepts)):
        for ref in round_refs:
            if ref is not None and ref.article is not None:
                law = catalog.sources[ref.source].law
                if law is not None:
                    refs[law, ref.article] = None
    return tuple(refs)

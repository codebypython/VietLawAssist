"""Ground known study concepts in reviewed source material before generating prose."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from functools import cache
from itertools import zip_longest
from pathlib import Path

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
    r"|(?:xet )?theo (?:cac )?tieu chi|tren cac phuong dien)"
)
_EXPLAIN = r"(?:giai thich|trinh bay|neu|dinh nghia|khai niem|the nao la)"
_LAW = r"(?:blds|bo luat dan su|blhs|bo luat hinh su)"
_EDITION = rf"{_LAW}(?: nam)? 2015(?: da)?(?: sua doi(?: bo sung)?(?: nam)? (?:2017|2025))?"
_BASIS = rf"(?:theo|dua vao|dua tren|can cu|dat trong) (?:{_EDITION}|(?:ly luan|giao trinh|kien thuc) (?:pldc|phap luat dai cuong))"
_POLITE = r"(?:(?:hay|vui long)(?: cho toi)? )?"
_EXAMPLE = (
    r"(?:va |dong thoi )?(?:cho|neu|lay) (?:mot )?vi du"
    r"(?: minh hoa)?(?: ngan)?(?: o muc minh hoa)?"
)
_CRIMINAL_EXAMPLE_SCOPE = r"(?: khong can mo ta cach pham toi)?"
_CONTEXT_MAX_CHARS = 2800
_DATE = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b")
_EVENT_YEAR = re.compile(r"\b(?:vao|xay ra|tai thoi diem|lap|ky|giao ket) nam ((?:19|20)\d{2})\b")
_FOREIGN_LAW = re.compile(
    r"\b(?:theo|can cu|dua vao) (?:phap luat|bo luat dan su|bo luat hinh su)"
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


@dataclass(frozen=True)
class Family:
    common: str
    axes: tuple[str, ...]
    axis_aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class Catalog:
    sources: dict[str, StudySource]
    families: dict[str, Family]
    aliases: dict[str, Concept]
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
        )
        for key, source in raw["sources"].items()
    }
    families = {
        key: Family(family["common"], tuple(family["axes"]), tuple(family.get("axis_aliases", ())))
        for key, family in raw["families"].items()
    }
    aliases: dict[str, Concept] = {}
    keys: set[str] = set()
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
            concept.key in keys
            or len(concept.cells) != len(families[concept.family].axes)
            or not all(concept.cells)
            or not concept.refs or not all(ref.source in sources for ref in concept.refs)
            or not concept.example
        ):
            raise ValueError(f"Incomplete or duplicated study concept {concept.key}")
        keys.add(concept.key)
        for phrase in (concept.term, *concept.aliases):
            alias = normalize_for_search(phrase)
            if not alias or (alias in aliases and aliases[alias] != concept):
                raise ValueError(f"Ambiguous study concept alias {phrase!r}")
            aliases[alias] = concept
    alternatives = "|".join(re.escape(alias) for alias in sorted(aliases, key=lambda a: (-len(a), a)))
    match = re.compile(rf"\b(?:{alternatives})\b")
    return Catalog(sources, families, aliases, match)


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
    for pattern, law in ((civil, "BLDS2015"), (criminal, "BLHS2015")):
        if re.search(pattern, normalized) and law not in laws:
            return False
        if any(year != "2015" for year in re.findall(pattern + r"(?: nam)? (\d{4})\b", normalized)):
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


def _render_comparison(concepts: list[Concept], catalogs: Catalog) -> str:
    family = catalogs.families[concepts[0].family]

    def row(cells: list[str]) -> str:
        return "| " + " | ".join(cells) + " |"

    lines = [
        f"**Điểm chung**. {family.common}",
        "",
        row(["Tiêu chí", *(concept.term for concept in concepts)]),
        "|" + "---|" * (len(concepts) + 1),
    ]
    lines.extend(row([axis, *(concept.cells[i] for concept in concepts)]) for i, axis in enumerate(family.axes))
    lines.append(row(["Căn cứ", *(_citations(concept, catalogs) for concept in concepts)]))
    for concept in concepts:
        lines.extend(("", f"- **Ví dụ** — {concept.term}. {concept.example}"))
        if concept.caution:
            lines.append(f"- **Lưu ý** — {concept.term}. {concept.caution}")
    return "\n".join(lines)


def _basis_and_example(example: str = _EXAMPLE) -> str:
    """The legal basis may precede or follow the request for an illustration."""
    return rf"(?:(?:{_BASIS})(?: {example})?|(?:{example})(?: {_BASIS})?)"


def _compare_tail(tail: str, family: Family, family_key: str) -> bool:
    example = _EXAMPLE
    if family_key == "criminalStages":
        example += _CRIMINAL_EXAMPLE_SCOPE
    modifiers = _basis_and_example(example)
    if not tail or re.fullmatch(modifiers, tail):
        return True
    topics = "|".join(
        re.escape(normalize_for_search(axis))
        for axis in sorted((*family.axes, *family.axis_aliases), key=len, reverse=True)
    )
    topic = rf"(?:{topics})"
    introduction = rf"(?:{_AXIS_INTRO} |{_POLITE}{_COMPARE_VERB} (?:{_AXIS_INTRO} )?)"
    additional_topic = rf" (?:(?:va|cung nhu) )?(?:{_AXIS_INTRO} )?{topic}"
    return bool(re.fullmatch(
        rf"(?:{_BASIS} )?{introduction}{topic}(?:{additional_topic})*(?: {modifiers})?",
        tail,
    ))


def answer_study_concept(question: str, mode: str) -> str | None:
    """Answer a self-contained concept question without assuming case facts."""
    if mode not in _SUPPORTED_MODES or not question or len(question) > 1600:
        return None
    normalized = normalize_for_search(question)
    mentions = _mentions(normalized)
    concepts = [mention.concept for mention in mentions]
    if not mentions or len(mentions) > 4 or not _compatible(question, normalized, concepts):
        return None

    catalog = _catalog()
    first = mentions[0]
    left = first.concept
    prefix = normalized[:first.start].strip()
    tail = normalized[first.end:].strip()
    if len(mentions) > 1:
        joins = [normalized[a.end:b.start].strip() for a, b in zip(mentions, mentions[1:])]
        connectors = {"va", "voi", "so voi", "cung"}
        if (
            len(set(concepts)) == len(concepts) and all(concept.family == left.family for concept in concepts)
            and re.fullmatch(rf"(?:{_BASIS} )?{_POLITE}{_COMPARE}(?: giua)?", prefix)
            and joins[-1] in connectors and all(join in connectors or not join for join in joins[:-1])
            and _compare_tail(normalized[mentions[-1].end:].strip(), catalog.families[left.family], left.family)
        ):
            return _render_comparison(concepts, catalog)
        return None

    explanation = re.fullmatch(
        rf"(?:{_BASIS} )?{_POLITE}{_EXPLAIN}(?: (?:khai niem|y nghia|noi dung)(?: cua)?)?", prefix,
    ) and re.fullmatch(rf"(?:{_basis_and_example()})?", tail)
    question_form = not prefix and re.fullmatch(rf"la gi(?: {_basis_and_example()})?", tail)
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
    if compare and {concept.key for concept in concepts} == {"joint"}:
        own_share = _SEVERAL_OBLIGATION.search(normalized)
        if own_share is not None:
            several = _catalog().aliases["nghia vu rieng re"]
            linked = Mention(several, own_share.start(), own_share.end())
            mentions = sorted([*mentions, linked], key=lambda hit: hit.start)
            concepts = list(dict.fromkeys(mention.concept for mention in mentions))
    if not concepts or len(concepts) > 4 or not _compatible(question, normalized, concepts):
        return []
    if compare and len(concepts) < 2:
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

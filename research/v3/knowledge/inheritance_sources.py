"""Build an offline article-level review map for the five K02 development drafts."""
from collections import Counter
from datetime import date
from hashlib import sha256
import json
from pathlib import Path

from .oracle import STAGES, case_digest
from .recovery import no_links, publish, require, unique


OWNER = Path.home() / ".codex/vietlaw-v3/03-knowledge"
OUTPUT = "evidence/inheritance-003/audit.json"
INPUT_PINS = {
    "drafts/oracle/exercises.json": "d6c82421b80738b8ed4959bdbf52a0579b08678405df70c6dcf3c6edf47fe1a9",
    "rubric.lock": "65eaf5bd86ea6a55268e104d1b0efe6e9c1597bd0d5f485b1460a696380fdc15",
    "evidence/K02/source-audit.json": "c04fdc4b7da2c5e9383db175a2fd66673ccaeeca4f7bed8a6b14878084b411f9",
    "evidence/official-recheck/official-evidence.json": "3741bedac8367cf1b5e49a7377c1c7feff438665e58f4278309109f86b6a0ff5",
    "evidence/special-laws/audit.json": "227c8447a4fac9e144d896a34639de0011af90d092e156232b8088a7246a9635",
}
CIVIL = "BLDS2015"
FAMILY = "HNGD2014"

CIVIL_QUESTIONS = {
    20: "Đối chiếu ngưỡng thành niên tại ngày mở thừa kế và tách năng lực hành vi khỏi khả năng lao động.",
    21: "Xác định tuổi tại ngày mở thừa kế nếu còn nghi vấn về thành niên.",
    209: "Xác nhận tỷ lệ quyền sở hữu của người để lại di sản từ chứng cứ có thẩm quyền.",
    611: "Chốt ngày mở thừa kế và lấy ngày đó làm mốc xác định diện hưởng.",
    612: "Tách tài sản riêng và phần quyền trong tài sản chung trước khi xác định di sản.",
    613: "Đối chiếu điều kiện tồn tại của người thừa kế tại thời điểm mở thừa kế.",
    615: "Đối chiếu nghĩa vụ tài sản của người chết và giới hạn thực hiện trong phạm vi di sản.",
    620: "Kiểm tra mục đích, văn bản, người nhận thông báo và thời điểm từ chối trước khi chia.",
    621: "Kiểm tra có căn cứ mất quyền hưởng hay ngoại lệ theo khoản 2 khi áp dụng.",
    626: "Xác định người được chỉ định, phần tài sản định đoạt và phạm vi quyền của người lập di chúc.",
    630: "Ghi rõ di chúc hợp pháp là giả thiết hay đã được đối chiếu các điều kiện tương ứng.",
    643: "Xác định thời điểm, phạm vi hiệu lực và phần định đoạt có thể thực hiện.",
    644: "Xác định đúng đối tượng, suất giả định, phần đã được hưởng và khả năng bù trừ. Kiểm khoản 2.",
    646: "Nếu điều khoản có tính chất di tặng, đối chiếu cách phân loại và ngoại lệ nghĩa vụ trong khoản 3.",
    650: "Xác định căn cứ chia theo pháp luật cho toàn bộ hoặc phần di sản tương ứng.",
    651: "Xác định hàng, người đủ điều kiện và nguyên tắc chia bằng nhau.",
    652: "Đối chiếu điều kiện thế vị và xác định suất của nhánh trước khi chia trong nhánh.",
    658: "Kiểm loại và thứ tự ưu tiên thanh toán trước khi xác định phần ròng.",
    659: "Kiểm cách thực hiện phân chia theo di chúc trong phạm vi hiệu lực.",
    660: "Kiểm phân chia theo pháp luật và điều kiện đặc biệt khi áp dụng.",
    688: "Kiểm sự kiện, giao dịch, thời hiệu và quy định chuyển tiếp nếu có dữ kiện trước hiệu lực.",
    689: "Đối chiếu mốc hiệu lực chung của Bộ luật Dân sự.",
}
FAMILY_QUESTIONS = {
    33: "Xác định phạm vi tài sản chung và kiểm căn cứ, chứng cứ phân loại.",
    43: "Xác định căn cứ về tài sản riêng khi tài sản được coi là riêng.",
    66: "Kiểm cơ chế xử lý tài sản chung khi một bên chết và thỏa thuận về chế độ tài sản nếu có.",
    131: "Đối chiếu quy định chuyển tiếp nếu quan hệ liên quan được xác lập trước hiệu lực.",
    132: "Đối chiếu ngày hiệu lực của Luật Hôn nhân và gia đình.",
}
COMMON = (611, 612, 613, 650, 651, 660, 688, 689)
DEBTS = (615, 658)
WILL = (626, 630, 643, 644, 659)

# Review issues and constraints only. The independent solution and case text stay in drafts.
CASE_CHECKS = {
    "ORACLE-K02-001": {
        "civil": (*DEBTS, *WILL, 620, 621, 646),
        "family": (),
        "assumptions": [
            "Đối chiếu phạm vi định đoạt, tính hợp pháp và hiệu lực của di chúc tại ngày mở thừa kế.",
            "Đối chiếu điều kiện hưởng bắt buộc và cách tính phần bù khi đã có phần hưởng theo luật.",
            "Kiểm căn cứ lựa chọn phần định đoạt dùng để bù và ghi riêng ý kiến chưa thống nhất.",
        ],
        "constraints": ["Tách phần chia theo luật và phần theo di chúc, tránh ghi nhận hai lần.",
                        "Kiểm phần bù và phần khấu trừ đối ứng bằng phân số."],
        "unresolved": [],
    },
    "ORACLE-K02-002": {
        "civil": (*DEBTS, 620, 621, 652),
        "family": (33, 43, 66, 131, 132),
        "assumptions": [
            "Kiểm chế độ tài sản và chứng cứ tài sản riêng trước khi tính di sản.",
            "Kiểm thời điểm chết và quan hệ của các nhánh khi xem xét thế vị.",
        ],
        "constraints": ["Kiểm số suất theo nhánh trước khi chia trong nhánh."],
        "unresolved": [],
    },
    "ORACLE-K02-003": {
        "civil": (*DEBTS, 620, 621),
        "family": (33, 66, 131, 132),
        "assumptions": [
            "Kiểm hiệu lực của việc từ chối theo Điều 620 và phân biệt với Điều 621.",
            "Xác nhận phần quyền sở hữu có sẵn trước khi xét quyền hưởng.",
        ],
        "constraints": ["Kiểm mẫu số của suất theo luật sau khi đối chiếu điều kiện hưởng."],
        "unresolved": [],
    },
    "ORACLE-K02-004": {
        "civil": (20, 21, *DEBTS, *WILL, 620, 621),
        "family": (),
        "assumptions": [
            "Tách tư cách thành niên, năng lực hành vi và khả năng lao động.",
            "Ghi rõ tình trạng hiệu lực di chúc và điều kiện loại trừ nếu có.",
        ],
        "constraints": ["Nếu xét nhánh giả định, ghi điều kiện và kiểm tổng riêng cho từng nhánh."],
        "unresolved": ["Xác minh khả năng lao động tại thời điểm liên quan trước khi áp dụng Điều 644."],
    },
    "ORACLE-K02-005": {
        "civil": (209, *DEBTS),
        "family": (),
        "assumptions": [
            "Kiểm chứng loại hình sở hữu chung và căn cứ xác định phần quyền theo Điều 209.",
        ],
        "constraints": ["Biểu diễn phần di sản theo tỷ lệ chưa biết, yêu cầu chứng cứ trước khi thay số."],
        "unresolved": ["Cần chứng cứ xác định tỷ lệ quyền sở hữu của người để lại di sản."],
    },
}
MATH_CONSTRAINTS = [
    "Dùng phân số tối giản xuyên suốt. Kiểm tổng di sản ròng sau khi tách quyền sở hữu và nghĩa vụ.",
    "Xác định suất theo luật theo diện đủ điều kiện. Khi áp dụng Điều 644, kiểm mức hai phần ba suất.",
    "Đối chiếu bảng phân bổ với tổng di sản ròng. Ghi riêng dữ kiện thiếu và điều kiện của từng nhánh.",
]


def load_pinned_input(owner, relative):
    path = owner / relative
    no_links(path)
    raw = path.read_bytes()
    require(sha256(raw).hexdigest() == INPUT_PINS[relative], f"Changed K02 audit input: {relative}")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)


def opening_date(value):
    result = date.fromisoformat(value)
    require(result.isoformat() == value and result.year == 2025, "Outside pinned K02 opening-date scope")
    return result


def article_pin(version, row, basis):
    status = "OFFICIAL_ARTICLE_PIN" if row else "ARTICLE_PIN_MISSING"
    return {"version": version, "evidence_status": status, "evidence": basis, **(row or {})}


def source_inventory(k02, official, special):
    civil_doc = k02["document"]
    family = next(doc for doc in special["documents"] if doc["code"] == FAMILY)
    known_civil = {int(row["article"]): row for row in k02["articles"]}
    civil_rows = {int(row["article"]): row for row in official["rows"] if row["code"] == CIVIL}
    family_rows = {row["article"]: row for row in family["rows"]}
    articles = {}
    for article in CIVIL_QUESTIONS:
        row = civil_rows.get(article)
        if row:
            info = {
                "heading_html_id": row["location"]["heading_html_id"],
                "official_normalized_sha256": row["official_normalized_sha256"],
            }
            if article in known_civil:
                original = known_civil[article]
                require(info["heading_html_id"] == original["heading_id"],
                        f"Article locator disagrees: {article}")
                info["k02_article_body_sha256"] = original["body_sha256"]
                info["title"] = original["heading"]
        else:
            original = known_civil.get(article)
            info = ({
                "heading_html_id": original["heading_id"],
                "official_normalized_sha256": original["body_sha256"],
                "title": original["heading"],
            } if original else None)
        articles[f"{CIVIL}:{article}"] = article_pin(
            civil_doc, info, "K02 source audit" if row is None and info else "VBPL-95942"
        )
    for article in FAMILY_QUESTIONS:
        row = family_rows.get(article)
        info = ({
            "heading_html_id": row["official_heading_id"],
            "official_normalized_sha256": row["official_body_sha256"],
        } if row else None)
        articles[f"{FAMILY}:{article}"] = article_pin(family["number"], info, family["official_url"])
    editions = {
        CIVIL: {
            "number": civil_doc,
            "issuing_body": k02["issuing_body"],
            "government_record": k02["metadata_url"],
            "official_html": official["official_html"]["VBPL-95942"],
            "signed_pdf": official["official_pdf"][civil_doc],
            "temporal_evidence": official["temporal_evidence"][CIVIL],
        },
        FAMILY: {
            "number": family["number"],
            "official_html": {"url": family["official_url"], "fragment_sha256": family["fragment_sha256"]},
            "temporal_evidence": {
                "basis": "52/2014/QH13, Điều 131–132",
                "general_effective_from": "2015-01-01",
                "status": "PENDING_ARTICLE_CHECK",
            },
        },
    }
    return articles, editions


def map_case(case, articles):
    check = CASE_CHECKS[case["id"]]
    day = opening_date(case["as_of"])
    public = {field: case[field] for field in ("id", "prompt", "as_of")}
    civil = sorted(set(COMMON).union(check["civil"]))
    require(set(case["required_articles"]) <= set(civil), "Draft contains an unmapped legal basis")
    bases = [
        {"ref": f"{code}:{number}", "review_question": questions[number]}
        for code, numbers, questions in (
            (CIVIL, civil, CIVIL_QUESTIONS),
            (FAMILY, check["family"], FAMILY_QUESTIONS),
        )
        for number in numbers
    ]
    require(bool(case.get("missing")) == bool(check["unresolved"]), "Draft missing-fact scope changed")
    return {
        "id": case["id"],
        "input_sha256": case_digest(public),
        "draft_required_articles": case["required_articles"],
        "temporal_check": {
            "opening_date": day.isoformat(),
            "status": "WITHIN_PINNED_2025_SCOPE",
            "civil_effective_from": "2017-01-01",
            "transition_review": "Rà các sự kiện liên quan trước hiệu lực theo Điều 688.",
            "family_edition_check": "PENDING_ARTICLE_CHECK" if check["family"] else "NOT_APPLICABLE",
        },
        "legal_bases": bases,
        "source_gaps": [
            basis["ref"] for basis in bases
            if articles[basis["ref"]]["evidence_status"] == "ARTICLE_PIN_MISSING"
        ],
        "review_assumptions": check["assumptions"],
        "math_constraints": check["constraints"],
        "unresolved_facts": check["unresolved"],
    }


def build_audit(owner=OWNER):
    drafts, rubric, k02, official, special = [
        load_pinned_input(owner, relative) for relative in INPUT_PINS
    ]
    require([row["id"] for row in drafts] == list(CASE_CHECKS), "Unexpected K02 exercise inventory")
    marks = rubric["modes"]["CIVIL_INHERIT"]
    require([item["weight"] for item in marks] == [2] * len(STAGES), "Changed inheritance rubric")
    require(k02["valid_from"] == official["temporal_evidence"][CIVIL]["general_effective_from"]
            == "2017-01-01", "Civil Code edition date disagrees")
    articles, editions = source_inventory(k02, official, special)
    cases = [map_case(case, articles) for case in drafts]
    return {
        "owner": "03",
        "task": "K02",
        "status": "PENDING_REVIEW",
        "no_release": True,
        "scope": "K02 development exercises, reviewer legal-source map",
        "input_sha256": INPUT_PINS.copy(),
        "editions": editions,
        "articles": articles,
        "rubric": [{"stage": stage, "points": item["weight"], "check": item["item"]}
                   for stage, item in zip(STAGES, marks)],
        "math_constraints": MATH_CONSTRAINTS,
        "cases": cases,
        "counts": {
            "cases": len(cases),
            "article_references": sum(len(case["legal_bases"]) for case in cases),
            "articles_by_evidence_status": dict(Counter(
                row["evidence_status"] for row in articles.values()
            )),
            "cases_with_unresolved_facts": sum(bool(case["unresolved_facts"]) for case in cases),
        },
    }


def main():
    result = build_audit()
    path = OWNER / OUTPUT
    publish(path, result)
    print(json.dumps(result["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()

"""Input contracts shared by the deterministic and independent grading stages."""

from __future__ import annotations

from datetime import date
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import re
from typing import Literal
import unicodedata

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr, model_validator

MODES = (
    "QPPL_STRUCTURE",
    "QHPL_STRUCTURE",
    "VPPL_ELEMENTS",
    "CIVIL_INHERIT",
    "CRIMINAL_AGE",
    "TRUE_FALSE",
    "GENERAL_THEORY",
    "FREE_CHAT",
)
Action = Literal["answer", "clarify", "refuse", "limit", "greet"]
Unit = Literal["VND", "YEARS", "MONTHS", "DAYS"]
NUMERIC_MODES = {"CIVIL_INHERIT", "CRIMINAL_AGE"}
MONEY_PATTERN = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]+)?|[0-9]+/[0-9]+)")


def exact_number(value: str) -> Fraction:
    if len(value) > 60 or not MONEY_PATTERN.fullmatch(value):
        raise ValueError("Số phải là số nguyên, thập phân dấu chấm hoặc phân số chính xác.")
    try:
        return Fraction(value)
    except ZeroDivisionError:
        raise ValueError("Mẫu số phải khác 0.") from None


def label_key(label: str) -> str:
    return " ".join(unicodedata.normalize("NFC", label).casefold().split())


def source_key(source_id: str) -> str:
    return label_key(source_id)


class NumericFact(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: StrictStr = Field(min_length=1, max_length=100)
    value: StrictStr = Field(min_length=1, max_length=60)
    unit: Unit

    @model_validator(mode="after")
    def valid_value(self) -> NumericFact:
        if self.fraction < 0 or not label_key(self.label):
            raise ValueError("Dữ kiện số phải có nhãn và giá trị không âm.")
        return self

    @property
    def key(self) -> tuple[str, str]:
        return label_key(self.label), self.unit

    @property
    def fraction(self) -> Fraction:
        return exact_number(self.value)


def require_distinct_numeric(facts: list[NumericFact]) -> None:
    if len({fact.key for fact in facts}) != len(facts):
        raise ValueError("Có hơn một giá trị cho cùng nhãn và đơn vị.")


class Oracle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Action = "answer"
    numeric: list[NumericFact] = Field(default_factory=list, max_length=40)
    estate_total: StrictStr | None = None
    age_verdict: Literal["liable", "not_liable"] | None = None
    offense_class: Literal["less_serious", "serious", "very_serious", "particularly_serious"] | None = None
    tf_verdict: Literal["true", "false"] | None = None
    numeric_required: bool | None = None

    @model_validator(mode="after")
    def valid_values(self) -> Oracle:
        require_distinct_numeric(self.numeric)
        if self.estate_total is not None:
            expected = exact_number(self.estate_total)
            if (expected < 0 or not self.numeric or any(f.unit != "VND" for f in self.numeric)
                    or sum((f.fraction for f in self.numeric), Fraction()) != expected):
                raise ValueError("Gói tham chiếu thừa kế phải bảo toàn đúng tổng di sản.")
        if self.numeric and self.numeric_required is False:
            raise ValueError("Dữ kiện số đã khai báo phải được đối chiếu.")
        return self


class Case(BaseModel):
    id: StrictStr = Field(min_length=1, max_length=160)
    family_id: StrictStr = Field(min_length=1, max_length=160)
    mode: StrictStr
    question: StrictStr = Field(min_length=1, max_length=25000)
    gold: StrictStr = Field(min_length=1, max_length=25000)
    required_sources: list[StrictStr] = Field(max_length=100)
    rubric: list[StrictStr] = Field(min_length=1, max_length=80)
    as_of: date | None = None
    oracle: Oracle = Field(default_factory=Oracle)

    @model_validator(mode="after")
    def valid_case(self) -> Case:
        if self.mode not in MODES:
            raise ValueError("Chế độ ngoài danh sách đã khóa.")
        if any(not label_key(x) for x in [self.id, self.family_id, self.question, self.gold, *self.rubric]):
            raise ValueError("Mục rỗng trong đề, đáp án hoặc barem.")
        if not all(source_key(x) for x in self.required_sources):
            raise ValueError("ID nguồn rỗng.")
        if len({source_key(s) for s in self.required_sources}) != len(self.required_sources):
            raise ValueError("Nguồn bắt buộc bị trùng.")
        if self.oracle.estate_total is not None and self.mode != "CIVIL_INHERIT":
            raise ValueError("Tổng di sản chỉ có ở dạng bài thừa kế.")
        return self


class Citation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: StrictStr = Field(min_length=1, max_length=200)
    quote: StrictStr | None = Field(default=None, min_length=1, max_length=12000)
    effective_from: date | None = None


class Prediction(BaseModel):
    id: StrictStr = Field(min_length=1, max_length=160)
    answer: StrictStr = Field(max_length=30000)
    mode: StrictStr | None = None
    action: Action | None = None
    citations: list[Citation | StrictStr] = Field(default_factory=list, max_length=150)
    numeric: list[NumericFact] = Field(default_factory=list, max_length=50)
    as_of: date | None = None
    # The model identity is checked locally. It is never included in the judge prompt.
    model_revision: StrictStr | None = None
    model_eligible: StrictBool | None = None
    model_attempted: StrictBool | None = None
    answer_source: StrictStr | None = None

    @model_validator(mode="after")
    def valid_prediction(self) -> Prediction:
        require_distinct_numeric(self.numeric)
        return self


def unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("JSON có tên trường trùng.")
    return result


def reject_constant(value: str) -> None:
    raise ValueError("JSON chứa số không hữu hạn.")


def require_nfc(value: object) -> None:
    if isinstance(value, str):
        value.encode("utf-8")
        if not unicodedata.is_normalized("NFC", value):
            raise ValueError("Văn bản phải ở dạng Unicode NFC.")
    elif isinstance(value, list):
        for item in value:
            require_nfc(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            require_nfc(key)
            require_nfc(item)


def strict_json(raw: str):
    value = json.loads(raw, object_pairs_hook=unique_object, parse_constant=reject_constant)
    require_nfc(value)
    return value


def read_rows(path: Path, model: type[Case] | type[Prediction]):
    """Read UTF-8 JSONL. Invalid input locations are reported without echoing text."""
    rows = {}
    with path.open("r", encoding="utf-8") as handle:
        for index, line in enumerate(handle, 1):
            try:
                if len(line) > 200_000:
                    raise ValueError("Dòng quá dài.")
                row = model.model_validate(strict_json(line))
                if row.id in rows:
                    raise ValueError("ID trùng giữa các dòng.")
                rows[row.id] = row
            except (ValueError, UnicodeError, RecursionError):
                raise ValueError(f"{path.name}: dòng {index} sai schema, Unicode hoặc trùng ID.") from None
    if not rows:
        raise ValueError(f"{path.name}: thiếu bản ghi.")
    return rows


def digest_file(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()

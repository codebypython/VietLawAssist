"""VietLawAssist Cloud V2 — Frozen Neuro-Symbolic Solver Contracts."""

from datetime import date
from enum import Enum
from fractions import Fraction
from typing import Any, List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_serializer, model_validator


class ArchetypeMode(str, Enum):
    """Official DUT exam-solving taxonomy (AUTO + 8 explicit modes)."""

    AUTO = "AUTO"
    QPPL_STRUCTURE = "QPPL_STRUCTURE"
    QHPL_STRUCTURE = "QHPL_STRUCTURE"
    VPPL_ELEMENTS = "VPPL_ELEMENTS"
    CIVIL_INHERIT = "CIVIL_INHERIT"
    CRIMINAL_AGE = "CRIMINAL_AGE"
    TRUE_FALSE = "TRUE_FALSE"
    GENERAL_THEORY = "GENERAL_THEORY"
    FREE_CHAT = "FREE_CHAT"


class HeirRelation(str, Enum):
    """Legal or testamentary relationship to the deceased."""

    # 1st order (Art. 651(1)(a))
    SPOUSE = "SPOUSE"
    CHILD = "CHILD"
    FATHER = "FATHER"
    MOTHER = "MOTHER"

    # 2nd order (Art. 651(1)(b))
    PATERNAL_GRANDFATHER = "PATERNAL_GRANDFATHER"
    PATERNAL_GRANDMOTHER = "PATERNAL_GRANDMOTHER"
    MATERNAL_GRANDFATHER = "MATERNAL_GRANDFATHER"
    MATERNAL_GRANDMOTHER = "MATERNAL_GRANDMOTHER"
    SIBLING = "SIBLING"
    GRANDCHILD_DIRECT = "GRANDCHILD_DIRECT"

    # 3rd order (Art. 651(1)(c))
    GREAT_GRANDPARENT = "GREAT_GRANDPARENT"
    UNCLE_AUNT = "UNCLE_AUNT"
    NEPHEW_NIECE = "NEPHEW_NIECE"

    # Representation & external testamentary beneficiaries
    GRANDCHILD_REPRESENTATION = "GRANDCHILD_REPRESENTATION"
    OTHER_WILL_BENEFICIARY = "OTHER_WILL_BENEFICIARY"


class HeirStatus(str, Enum):
    """Eligibility status under Civil Code 2015."""

    ALIVE = "ALIVE"
    PREDECEASED = "PREDECEASED"
    DISINHERITED = "DISINHERITED"
    UNWORTHY_621 = "UNWORTHY_621"
    DISCLAIMED_620 = "DISCLAIMED_620"


class HeirNode(BaseModel):
    """Recursive heir tree node supporting Art. 651 orders 1-3 and Art. 652 representation."""

    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    relation: HeirRelation
    age: Optional[int] = Field(default=None, ge=0, le=150)
    is_minor: bool = False
    is_incapable_of_work: bool = False
    status: HeirStatus = HeirStatus.ALIVE
    will_share_fraction: Optional[str] = None
    will_amount_vnd: Optional[int] = Field(default=None, ge=0)
    is_di_tang_646: bool = False
    children: List["HeirNode"] = Field(default_factory=list)

    @field_validator("will_share_fraction")
    @classmethod
    def _validate_fraction_str(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        try:
            frac = Fraction(cleaned)
        except (ValueError, ZeroDivisionError) as exc:
            raise ValueError(f"Invalid will_share_fraction '{value}'.") from exc
        if frac < 0 or frac > 1:
            raise ValueError("will_share_fraction must be between 0 and 1.")
        return cleaned


HeirNode.model_rebuild()


class InheritanceCaseState(BaseModel):
    """Canonical structured state for CIVIL_INHERIT deterministic computation."""

    model_config = ConfigDict(extra="forbid")

    deceased_name: str
    spouse_name: Optional[str] = None
    tai_san_chung_vnd: int = Field(default=0, ge=0)
    tai_san_rieng_vnd: int = Field(default=0, ge=0)
    no_chung_vo_chong_vnd: int = Field(default=0, ge=0)
    no_rieng_vnd: int = Field(default=0, ge=0)
    chi_phi_mai_tang_vnd: int = Field(default=0, ge=0)
    stated_net_estate_vnd: Optional[int] = Field(default=None, ge=0, strict=True)
    has_valid_will: bool = False
    will_is_invalid: bool = False
    heirs: List[HeirNode] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_will_status(self) -> "InheritanceCaseState":
        if self.will_is_invalid and self.has_valid_will:
            raise ValueError("Di chúc không thể vừa hợp pháp vừa không hợp pháp.")
        return self

    def compute_net_estate_fraction(self) -> Fraction:
        """Compute exact net estate in VND using Fractions without clamping joint debt overflow.

        If spouse_name is present, half of (tai_san_chung_vnd - no_chung_vo_chong_vnd)
        belongs to the deceased; when joint debt exceeds joint assets, half of the
        unpaid joint debt naturally deducts from tai_san_rieng_vnd.
        If spouse_name is None (single or divorced), joint assets/debts are not halved.
        A stated net estate already reflects ownership, debts and expenses.
        """
        if self.stated_net_estate_vnd is not None:
            return Fraction(self.stated_net_estate_vnd, 1)
        if self.spouse_name is not None:
            deceased_joint_portion = Fraction(
                self.tai_san_chung_vnd - self.no_chung_vo_chong_vnd,
                2,
            )
        else:
            deceased_joint_portion = Fraction(
                self.tai_san_chung_vnd - self.no_chung_vo_chong_vnd,
                1,
            )
        raw_net = (
            deceased_joint_portion
            + Fraction(self.tai_san_rieng_vnd, 1)
            - Fraction(self.no_rieng_vnd, 1)
            - Fraction(self.chi_phi_mai_tang_vnd, 1)
        )
        return max(Fraction(0, 1), raw_net)


class PatchOpType(str, Enum):
    """Supported deterministic What-If state mutations."""

    SET_FIELD = "SET_FIELD"
    UPDATE_HEIR_STATUS = "UPDATE_HEIR_STATUS"
    ADD_HEIR = "ADD_HEIR"
    REMOVE_HEIR = "REMOVE_HEIR"


class PatchOperation(BaseModel):
    """Single deterministic mutation applied to InheritanceCaseState."""

    model_config = ConfigDict(extra="forbid")

    op: PatchOpType
    target_id: Optional[str] = None
    field: Optional[str] = None
    value: Any = None


class HeirShareAllocation(BaseModel):
    """Exact share and VND allocation for one heir."""

    model_config = ConfigDict(extra="forbid")

    heir_id: str
    heir_name: str
    relation: HeirRelation
    exact_fraction: str
    amount_vnd: int = Field(ge=0)
    forced_heir_644_topup_vnd: int = Field(default=0, ge=0)
    legal_basis: List[str] = Field(default_factory=list)


class DirectIntestateShare(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    amount: str


class RepresentedIntestateShare(DirectIntestateShare):
    root: str
    parent: str
    branch_amount: str


class InheritanceRepresentation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    direct: List[DirectIntestateShare]
    represented: List[RepresentedIntestateShare]


class InheritanceSolverResult(BaseModel):
    """Verified deterministic output from inheritance_v2 solver."""

    model_config = ConfigDict(extra="forbid")

    net_estate_vnd: int = Field(ge=0)
    intestate_order_used: Optional[int] = None
    art_644_applied: bool = False
    state_escheat_622_vnd: int = Field(default=0, ge=0)
    allocations: List[HeirShareAllocation] = Field(default_factory=list)
    conservation_verified: bool
    steps: List[str] = Field(default_factory=list)
    citations: List[str] = Field(default_factory=list)
    representation_basis: Optional[InheritanceRepresentation] = None

    @model_serializer(mode="wrap")
    def _omit_unused_representation(self, handler):
        result = handler(self)
        if self.representation_basis is None:
            result.pop("representation_basis", None)
        return result


class CrimeSeverity(str, Enum):
    """Crime classification under Article 9 Penal Code 2015 (amended 2017)."""

    LESS_SERIOUS = "LESS_SERIOUS"
    SERIOUS = "SERIOUS"
    VERY_SERIOUS = "VERY_SERIOUS"
    EXTREMELY_SERIOUS = "EXTREMELY_SERIOUS"


class CriminalAgeInput(BaseModel):
    """Structured input for CRIMINAL_AGE deterministic solver."""

    model_config = ConfigDict(extra="forbid")

    subject_name: str = "Chủ thể"
    age_years: Optional[float] = Field(default=None, ge=0.0, le=150.0)
    offense_date: Optional[date] = None
    birth_year: Optional[int] = Field(default=None, ge=1900, le=2100)
    birth_month: Optional[int] = Field(default=None, ge=1, le=12)
    birth_day: Optional[int] = Field(default=None, ge=1, le=31)
    birth_quarter: Optional[int] = Field(default=None, ge=1, le=4)
    birth_half: Optional[int] = Field(default=None, ge=1, le=2)
    forensic_age_min: Optional[int] = Field(default=None, ge=0, le=150)
    forensic_age_max: Optional[int] = Field(default=None, ge=0, le=150)
    offense_name: str
    offense_article_blhs: Optional[int] = Field(default=None, ge=1)
    offense_clause_blhs: Optional[int] = Field(default=None, ge=1, le=10)
    asset_or_damage_vnd: Optional[int] = Field(default=None, ge=0)
    max_penalty_years: Optional[int] = Field(default=None, ge=0)
    severity: Optional[CrimeSeverity] = None
    is_intentional: Optional[bool] = None


class CriminalAgeResult(BaseModel):
    """Verified output covering Art. 9, Art. 12(1)/(2) 28-crime catalog, and Art. 417 BLTTHS."""

    model_config = ConfigDict(extra="forbid")

    subject_name: str
    age_years: float
    art_417_applied: bool = False
    art_417_rule: Optional[str] = None
    liable_for_criminal_responsibility: bool
    severity_resolved: CrimeSeverity
    in_art_12_clause_2_catalog: bool
    matched_article_blhs: Optional[int] = None
    resolved_from_db: bool = False
    source_clause_path: Optional[str] = None
    applicable_articles: List[str] = Field(default_factory=list)
    reasoning_summary: str

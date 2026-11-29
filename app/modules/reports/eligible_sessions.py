"""Daftar sesi beserta kelayakannya untuk laporan. PBI-15 SCRUM-79 SCRUM-313.

Supaya halaman pembuat laporan bisa menandai sesi yang belum layak sebelum pengguna menekan
Buat (dan baru menerima 409). Aturan kelayakannya tetap satu: eligibility_problems dari
SCRUM-301. Layak di sini hanya soal satu sesi; dua sesi layak masih bisa ditolak saat dibuat
bila rubrik, penilai, atau suite-nya berbeda.

Pembaca sesi dan pencarian label massal disediakan oleh dependency modul reports.
"""

import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from app.modules.cases.models import SplitTag
from app.modules.reports.comparison_rules import (
    eligibility_problems,
    ineligibility_message,
)
from app.modules.reports.models import MeasurementFilter
from app.modules.reports.report_planning import KINDS_BY_FILTER
from app.modules.reports.session_record import SessionRecordReader
from app.modules.runs.models import SessionPurpose, SessionStatus, SessionType

LabelLookup = Callable[[set[uuid.UUID]], dict[uuid.UUID, str]]


@dataclass(frozen=True)
class IneligibilityReason:
    code: str
    message: str


@dataclass(frozen=True)
class EligibleSession:
    session_id: uuid.UUID
    label: str
    product_id: uuid.UUID
    product_name: str
    created_at: datetime | None
    session_type: SessionType
    purpose: SessionPurpose
    status: SessionStatus
    judge_model_version: str | None
    rubric_label: str | None
    suite_labels: tuple[str, ...]
    case_counts: Counter[SplitTag]
    eligible: bool
    reasons: tuple[IneligibilityReason, ...]

    @property
    def case_kinds(self) -> tuple[SplitTag, ...]:
        return tuple(tag for tag in SplitTag if self.case_counts[tag])


class SessionValidity(StrEnum):
    ALL = "all"
    VALID = "valid"
    INVALID = "invalid"


@dataclass(frozen=True)
class EligibleSessionQuery:
    """Pencarian dan penyaringan daftar sesi untuk pemilih sesi. Semua kriteria digabung (AND)."""

    q: str | None = None
    validity: SessionValidity = SessionValidity.ALL
    product_id: uuid.UUID | None = None

    def matches(self, item: "EligibleSession") -> bool:
        return (
            self._matches_text(item)
            and self._matches_validity(item)
            and self._matches_product(item)
        )

    def _matches_text(self, item: "EligibleSession") -> bool:
        needle = (self.q or "").strip().casefold()
        if not needle:
            return True
        haystacks = (item.label, item.product_name, str(item.session_id))
        return any(needle in text.casefold() for text in haystacks)

    def _matches_product(self, item: "EligibleSession") -> bool:
        return self.product_id is None or item.product_id == self.product_id

    def _matches_validity(self, item: "EligibleSession") -> bool:
        if self.validity is SessionValidity.VALID:
            return item.eligible
        if self.validity is SessionValidity.INVALID:
            return not item.eligible
        return True


class EligibleSessionLister:
    def __init__(
        self, reader: SessionRecordReader, *, rubric_labels: LabelLookup, suite_names: LabelLookup
    ) -> None:
        self._reader = reader
        self._rubric_labels = rubric_labels
        self._suite_names = suite_names

    def list(
        self,
        *,
        measurement_filter: MeasurementFilter = MeasurementFilter.ALL,
        query: EligibleSessionQuery = EligibleSessionQuery(),
    ) -> list[EligibleSession]:
        """Sesi aktif yang cocok dengan query, menurut urutan pembaca, dengan semua alasannya."""
        kinds = KINDS_BY_FILTER[measurement_filter]
        records = [
            record
            for record in self._reader.read(self._reader.list_ids())
            if record.measurement_kind in kinds
        ]
        rubrics = self._rubric_labels(
            {
                record.facts.rubric_version_id
                for record in records
                if record.facts.rubric_version_id is not None
            }
        )
        suites = self._suite_names(
            {suite for record in records for suite in record.facts.suite_ids}
        )
        items = []
        for record in records:
            facts = record.facts
            reasons = tuple(
                IneligibilityReason(code, ineligibility_message(code))
                for code in eligibility_problems(facts)
            )
            item = EligibleSession(
                session_id=facts.session_id,
                label=record.label,
                product_id=facts.product_id,
                product_name=facts.product_name,
                created_at=record.created_at,
                session_type=SessionType(facts.session_type),
                purpose=SessionPurpose(facts.purpose),
                status=SessionStatus(facts.status),
                judge_model_version=facts.judge_model_version,
                rubric_label=rubrics.get(facts.rubric_version_id)
                if facts.rubric_version_id
                else None,
                suite_labels=tuple(sorted(suites[s] for s in facts.suite_ids if s in suites)),
                case_counts=Counter(SplitTag(ref.split_tag) for ref in facts.snapshot_cases),
                eligible=not reasons,
                reasons=reasons,
            )
            if query.matches(item):
                items.append(item)
        return items

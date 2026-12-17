from datetime import date, datetime

from sqlalchemy import (
    DDL,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    event,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from saakshya.db import Base, utc_now
from saakshya.domain import (
    Confidentiality,
    DocType,
    IssueProfile,
    LifecycleStage,
    ParseStatus,
    Role,
    Unit,
)


def _enum(e: type) -> Enum:
    return Enum(e, native_enum=False, length=32, values_callable=lambda x: [m.value for m in x])


class Case(Base):
    __tablename__ = "cases"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(100), unique=True)
    issuer_name: Mapped[str] = mapped_column(String(200))
    issue_profile: Mapped[IssueProfile] = mapped_column(_enum(IssueProfile))
    lifecycle_stage: Mapped[LifecycleStage] = mapped_column(_enum(LifecycleStage))
    as_of: Mapped[datetime] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)

    documents: Mapped[list["Document"]] = relationship(back_populates="case")


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    doc_type: Mapped[DocType] = mapped_column(_enum(DocType))
    file_name: Mapped[str] = mapped_column(String(500))
    version_label: Mapped[str | None] = mapped_column(String(100))
    doc_date: Mapped[date | None] = mapped_column(Date)
    source_owner: Mapped[str] = mapped_column(String(200))
    confidentiality: Mapped[Confidentiality] = mapped_column(_enum(Confidentiality))
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    storage_path: Mapped[str] = mapped_column(String(1000))
    ingested_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    retrieved_at: Mapped[datetime | None] = mapped_column(DateTime)
    source_url: Mapped[str | None] = mapped_column(String(2000))
    hierarchy_rank: Mapped[int | None] = mapped_column(Integer)
    page_count: Mapped[int | None] = mapped_column(Integer)
    parse_status: Mapped[ParseStatus] = mapped_column(
        _enum(ParseStatus), default=ParseStatus.pending
    )
    parse_error: Mapped[str | None] = mapped_column(Text)
    duplicate_of: Mapped[int | None] = mapped_column(ForeignKey("documents.id"))
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)

    case: Mapped[Case] = relationship(back_populates="documents")
    pages: Mapped[list["Page"]] = relationship(back_populates="document", order_by="Page.page_no")
    sections: Mapped[list["SectionSpan"]] = relationship(back_populates="document")


class Page(Base):
    __tablename__ = "pages"
    __table_args__ = (UniqueConstraint("document_id", "page_no"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"))
    page_no: Mapped[int] = mapped_column(Integer)
    width_pt: Mapped[float] = mapped_column(Float)
    height_pt: Mapped[float] = mapped_column(Float)
    text: Mapped[str] = mapped_column(Text, default="")
    words_json: Mapped[str] = mapped_column(Text, default="[]")
    is_scanned: Mapped[bool] = mapped_column(Boolean, default=False)
    ocr_confidence: Mapped[float | None] = mapped_column(Float)
    ocr_b_text: Mapped[str] = mapped_column(Text, default="")
    ocr_b_confidence: Mapped[float | None] = mapped_column(Float)
    printed_page_no: Mapped[int | None] = mapped_column(Integer)
    image_path: Mapped[str] = mapped_column(String(1000), default="")

    document: Mapped[Document] = relationship(back_populates="pages")


class SectionSpan(Base):
    __tablename__ = "section_spans"
    __table_args__ = (
        CheckConstraint("method IN ('toc', 'header_scan')", name="ck_section_method"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"), index=True)
    section_key: Mapped[str] = mapped_column(String(100))
    title_as_found: Mapped[str] = mapped_column(String(500))
    start_page: Mapped[int] = mapped_column(Integer)
    end_page: Mapped[int] = mapped_column(Integer)
    method: Mapped[str] = mapped_column(String(20))  # "toc" | "header_scan"

    document: Mapped[Document] = relationship(back_populates="sections")


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(100), unique=True)
    display_name: Mapped[str] = mapped_column(String(200))
    role: Mapped[Role] = mapped_column(_enum(Role))
    password_hash: Mapped[str] = mapped_column(String(300), default="")
    active: Mapped[bool] = mapped_column(default=True)


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int | None] = mapped_column(ForeignKey("cases.id"), index=True)
    actor: Mapped[str] = mapped_column(String(100))
    action: Mapped[str] = mapped_column(String(100))
    entity_type: Mapped[str] = mapped_column(String(100))
    entity_id: Mapped[str] = mapped_column(String(100))
    before_json: Mapped[str | None] = mapped_column(Text)
    after_json: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    version: Mapped[int | None] = mapped_column(Integer)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utc_now)  # naive UTC
    prev_hash: Mapped[str] = mapped_column(
        String(64), unique=True
    )  # one successor per tail: forks rejected
    hash: Mapped[str] = mapped_column(String(64))


class FieldCandidate(Base):
    """One extracted value with its evidence. Append-only: the pipeline never updates or
    deletes a candidate (enforced by SQLite triggers below)."""

    __tablename__ = "field_candidates"
    __table_args__ = (
        CheckConstraint("status IN ('found', 'not_found', 'error')", name="ck_candidate_status"),
        CheckConstraint("status != 'found' OR value IS NOT NULL", name="ck_candidate_found_value"),
        Index("ix_field_candidates_case_field", "case_id", "field_id", "period"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"))
    field_id: Mapped[str] = mapped_column(String(100))
    period: Mapped[str | None] = mapped_column(String(20))
    value: Mapped[str | None] = mapped_column(Text)
    unit: Mapped[Unit] = mapped_column(_enum(Unit))
    scale: Mapped[str] = mapped_column(String(16), default="none")
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"), index=True)
    page_no: Mapped[int | None] = mapped_column(Integer)
    quote: Mapped[str | None] = mapped_column(Text)
    row_label: Mapped[str | None] = mapped_column(Text)
    # "consolidated" | "standalone" when the source column states it; None when it does not.
    # A standalone period beside consolidated ones is not comparable (NON_COMPARABLE_PERIOD).
    basis: Mapped[str | None] = mapped_column(String(16))
    extractor: Mapped[str] = mapped_column(String(200))  # "rule:<name>" | "llm:<provider>:<model>"
    status: Mapped[str] = mapped_column(String(16))
    error: Mapped[str | None] = mapped_column(Text)
    run_id: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


for _op in ("UPDATE", "DELETE"):
    event.listen(
        FieldCandidate.__table__,
        "after_create",
        DDL(
            f"CREATE TRIGGER field_candidates_no_{_op.lower()} BEFORE {_op} ON field_candidates "
            "BEGIN SELECT RAISE(ABORT, 'field_candidates is append-only'); END"
        ).execute_if(dialect="sqlite"),
    )


class FieldValue(Base):
    """The value chosen for one field and period in one run, with its five gate results."""

    __tablename__ = "field_values"
    __table_args__ = (
        CheckConstraint(
            "status IN ('usable', 'review', 'exception', 'missing')", name="ck_field_value_status"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    field_id: Mapped[str] = mapped_column(String(100))
    period: Mapped[str | None] = mapped_column(String(20))
    run_id: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
    value: Mapped[str | None] = mapped_column(Text)
    unit: Mapped[Unit | None] = mapped_column(_enum(Unit))
    candidate_id: Mapped[int | None] = mapped_column(ForeignKey("field_candidates.id"))
    basis: Mapped[str | None] = mapped_column(String(16))  # from the chosen candidate
    gates_json: Mapped[str] = mapped_column(Text, default="[]")  # [{gate, result, detail}] x5
    gates_passed: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


# Unique on (case, field, period, run). A NULL period must collide with another NULL period,
# which a plain UNIQUE constraint does not do in SQLite, hence the coalesce expression index.
Index(
    "uq_field_values_case_field_period_run",
    FieldValue.case_id,
    FieldValue.field_id,
    func.coalesce(FieldValue.period, ""),
    FieldValue.run_id,
    unique=True,
)


class AnalysisRun(Base):
    """One analysis over one extraction run at one lifecycle stage and as_of. Append-only."""

    __tablename__ = "analysis_runs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # <yyyymmddTHHMMSSZ>-analysis
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    extraction_run_id: Mapped[str] = mapped_column(String(64))
    lifecycle_stage: Mapped[LifecycleStage] = mapped_column(_enum(LifecycleStage))
    as_of: Mapped[datetime] = mapped_column(DateTime)
    bid_amount: Mapped[str | None] = mapped_column(String(32))
    conclusion: Mapped[str | None] = mapped_column(String(64))
    provisional: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class FactRow(Base):
    """One fact of an analysis (see `saakshya.analyse.facts`). Append-only."""

    __tablename__ = "fact_rows"

    id: Mapped[int] = mapped_column(primary_key=True)
    analysis_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"), index=True)
    field_id: Mapped[str] = mapped_column(String(100))
    period: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(16))
    value: Mapped[str | None] = mapped_column(Text)
    unit: Mapped[Unit | None] = mapped_column(_enum(Unit))
    basis: Mapped[str | None] = mapped_column(String(16))
    basis_source: Mapped[str | None] = mapped_column(String(16))
    candidate_id: Mapped[int | None] = mapped_column(ForeignKey("field_candidates.id"))
    document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id"))
    page_no: Mapped[int | None] = mapped_column(Integer)
    retrieved_at: Mapped[datetime | None] = mapped_column(DateTime)
    stale: Mapped[bool] = mapped_column(Boolean, default=False)
    gates_passed: Mapped[int] = mapped_column(Integer, default=0)
    alternatives_json: Mapped[str] = mapped_column(Text, default="[]")
    suggested_candidate_id: Mapped[int | None] = mapped_column(ForeignKey("field_candidates.id"))
    reasons_json: Mapped[str] = mapped_column(Text, default="[]")
    gates_json: Mapped[str] = mapped_column(Text, default="[]")  # [{gate, result, detail}] x5
    quote: Mapped[str | None] = mapped_column(Text)  # the cited quote (a candidate's or a reviewer's)
    override_id: Mapped[int | None] = mapped_column(ForeignKey("field_overrides.id"))
    review_state: Mapped[str] = mapped_column(String(20), default="extracted")


class MetricRow(Base):
    """One computed metric of an analysis (mirrors `MetricResult`). Append-only."""

    __tablename__ = "metric_rows"

    id: Mapped[int] = mapped_column(primary_key=True)
    analysis_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"), index=True)
    metric_id: Mapped[str] = mapped_column(String(100))
    period: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(16))
    result: Mapped[str | None] = mapped_column(String(64))  # exact Decimal text
    display: Mapped[str] = mapped_column(Text)
    unit: Mapped[Unit] = mapped_column(_enum(Unit))
    formula: Mapped[str] = mapped_column(Text)
    excel_hint: Mapped[str] = mapped_column(Text)
    inputs_json: Mapped[str] = mapped_column(Text, default="[]")
    refusal_code: Mapped[str | None] = mapped_column(String(64))
    reason: Mapped[str | None] = mapped_column(Text)
    cross_check_json: Mapped[str | None] = mapped_column(Text)


class PolicyRow(Base):
    """One rule's result in an analysis (mirrors `RuleResult`), in rule order. Append-only."""

    __tablename__ = "policy_rows"

    id: Mapped[int] = mapped_column(primary_key=True)
    analysis_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"), index=True)
    ordinal: Mapped[int] = mapped_column(Integer)
    rule_id: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16))
    measure_display: Mapped[str | None] = mapped_column(Text)
    threshold: Mapped[str | None] = mapped_column(String(64))
    comparator: Mapped[str] = mapped_column(String(32))
    reasons_json: Mapped[str] = mapped_column(Text, default="[]")
    inputs_json: Mapped[str] = mapped_column(Text, default="[]")
    near_limit: Mapped[bool] = mapped_column(Boolean, default=False)


class AnalysisException(Base):
    """One item a person must look at (see `saakshya.analyse.exceptions`). Append-only; a
    dismissal is a separate `ExceptionDismissal` row."""

    __tablename__ = "analysis_exceptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    analysis_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"), index=True)
    category: Mapped[str] = mapped_column(String(32))
    severity: Mapped[str] = mapped_column(String(16))
    hard_block: Mapped[bool] = mapped_column(Boolean)
    entity_type: Mapped[str] = mapped_column(String(16))
    entity_id: Mapped[str] = mapped_column(String(100))
    period: Mapped[str | None] = mapped_column(String(20))
    message: Mapped[str] = mapped_column(Text)


class ExceptionDismissal(Base):
    """A person's decision to accept an exception, with the reason. Append-only; at most one
    per exception. A dismissal carried into a later analysis (actor `system`) points at the
    original human dismissal through `carried_from`."""

    __tablename__ = "exception_dismissals"

    id: Mapped[int] = mapped_column(primary_key=True)
    exception_id: Mapped[int] = mapped_column(
        ForeignKey("analysis_exceptions.id"), unique=True
    )
    actor: Mapped[str] = mapped_column(String(100))
    reason: Mapped[str] = mapped_column(Text)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    carried_from: Mapped[int | None] = mapped_column(ForeignKey("exception_dismissals.id"))


class OutputVersion(Base):
    """One rendered output pack of a case (`outputs/<slug>/v<N>/`). Append-only; the version
    number is unique per case and `files_json` lists `{name, sha256, bytes}` of every file."""

    __tablename__ = "output_versions"
    __table_args__ = (UniqueConstraint("case_id", "version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    analysis_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"))
    provider: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    files_json: Mapped[str] = mapped_column(Text, default="[]")


class FieldOverride(Base):
    """A reviewer's decision on one (field, period): verify, correct, reject or resolve a
    conflict. Append-only; the latest row (by id) per (field, period) is the one applied at the
    next analysis. A fact row is never edited."""

    __tablename__ = "field_overrides"
    __table_args__ = (
        CheckConstraint(
            "action IN ('verify', 'correct', 'reject', 'resolve')", name="ck_override_action"
        ),
        CheckConstraint("length(trim(reason)) > 0", name="ck_override_reason"),
        CheckConstraint(
            "scale IN ('none', 'thousand', 'lakh', 'million', 'crore')", name="ck_override_scale"
        ),
        Index("ix_field_overrides_case_field", "case_id", "field_id", "period"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"))
    field_id: Mapped[str] = mapped_column(String(100))
    period: Mapped[str | None] = mapped_column(String(20))
    action: Mapped[str] = mapped_column(String(16))
    value: Mapped[str | None] = mapped_column(Text)
    unit: Mapped[Unit | None] = mapped_column(_enum(Unit))
    scale: Mapped[str] = mapped_column(String(16), default="none")
    replaced_value: Mapped[str | None] = mapped_column(Text)
    replaced_status: Mapped[str | None] = mapped_column(String(16))
    chosen_candidate_id: Mapped[int | None] = mapped_column(ForeignKey("field_candidates.id"))
    document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id"))
    page_no: Mapped[int | None] = mapped_column(Integer)
    quote: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(String(100))
    based_on_analysis_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class OutputTransition(Base):
    """One move of an output version through the review workflow (submit, return, approve).
    Append-only: the state of a version is the `to_state` of its latest transition."""

    __tablename__ = "output_transitions"
    __table_args__ = (
        CheckConstraint("action IN ('submit', 'return', 'approve')", name="ck_transition_action"),
        CheckConstraint(
            "from_state IN ('draft', 'in_review', 'changes_requested', 'approved') AND "
            "to_state IN ('draft', 'in_review', 'changes_requested', 'approved')",
            name="ck_transition_states",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    output_version_id: Mapped[int] = mapped_column(ForeignKey("output_versions.id"), index=True)
    action: Mapped[str] = mapped_column(String(16))
    from_state: Mapped[str] = mapped_column(String(20))
    to_state: Mapped[str] = mapped_column(String(20))
    actor: Mapped[str] = mapped_column(String(100))
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class Comment(Base):
    """A note a person left on a field, metric, rule, note section, exception or output.
    Append-only."""

    __tablename__ = "comments"
    __table_args__ = (
        CheckConstraint(
            "entity_type IN ('field', 'metric', 'rule', 'note_section', 'exception', 'output')",
            name="ck_comment_entity_type",
        ),
        CheckConstraint("length(trim(body)) > 0", name="ck_comment_body"),
        Index("ix_comments_case_entity", "case_id", "entity_type", "entity_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"))
    entity_type: Mapped[str] = mapped_column(String(16))
    entity_id: Mapped[str] = mapped_column(String(100))
    period: Mapped[str | None] = mapped_column(String(20))
    body: Mapped[str] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


for _table in (
    AnalysisRun.__table__,
    FactRow.__table__,
    MetricRow.__table__,
    PolicyRow.__table__,
    AnalysisException.__table__,
    ExceptionDismissal.__table__,
    OutputVersion.__table__,
    FieldOverride.__table__,
    Comment.__table__,
    OutputTransition.__table__,
):
    for _op in ("UPDATE", "DELETE"):
        event.listen(
            _table,
            "after_create",
            DDL(
                f"CREATE TRIGGER {_table.name}_no_{_op.lower()} BEFORE {_op} ON {_table.name} "
                f"BEGIN SELECT RAISE(ABORT, '{_table.name} is append-only'); END"
            ).execute_if(dialect="sqlite"),
        )


class PipelineJob(Base):
    """One New IPO pipeline run (`saakshya.pipeline.new_ipo`). `stages_json` lists
    `{name, status, started_at, finished_at, detail}` per stage; status is queued, running,
    succeeded, failed, cancelled or interrupted."""

    __tablename__ = "pipeline_jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    case_slug: Mapped[str] = mapped_column(String(40), index=True)
    issuer_name: Mapped[str] = mapped_column(String(200), default="")
    provider: Mapped[str] = mapped_column(String(32))
    bid: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(16), index=True)
    stages_json: Mapped[str] = mapped_column(Text, default="[]")
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)

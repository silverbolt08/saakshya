import logging
from datetime import UTC, datetime
from pathlib import Path

import yaml
from pydantic import AwareDatetime, BaseModel, ValidationError, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from saakshya.case_service import create_case
from saakshya.db import to_naive_utc
from saakshya.domain import IssueProfile, LifecycleStage, ParseStatus
from saakshya.ingest.registry import DocumentMeta, register_document, sha256_file
from saakshya.models import Case, Document
from saakshya.pipeline.ingest_job import run_ingest_job
from saakshya.settings import Settings

_GLOB_CHARS = set("*?[")
_PLACEHOLDER_AT = datetime(1970, 1, 1, tzinfo=UTC)

logger = logging.getLogger(__name__)


def _is_glob(path: str) -> bool:
    return any(c in path for c in _GLOB_CHARS)


class ManifestDocument(BaseModel):
    path: str
    original_name: str | None = None
    optional: bool = False
    from_sidecar: bool = False
    meta: DocumentMeta

    @model_validator(mode="before")
    @classmethod
    def _snapshot_provenance_comes_from_sidecars(cls, data):
        if isinstance(data, dict):
            meta = dict(data.get("meta") or {})
            if meta.get("doc_type") == "market_snapshot" and not (
                meta.get("retrieved_at") and meta.get("source_url")
            ):
                meta["retrieved_at"] = _PLACEHOLDER_AT
                meta["source_url"] = "sidecar"
                data = {**data, "meta": meta, "from_sidecar": True}
        return data


class CaseManifest(BaseModel):
    slug: str
    issuer_name: str
    issue_profile: IssueProfile
    lifecycle_stage: LifecycleStage
    as_of: AwareDatetime  # naive timestamps are rejected
    documents: list[ManifestDocument]


class SeedReport(BaseModel):
    case_id: int
    registered: int
    skipped_missing_optional: list[str]
    missing_required: list[str]
    skipped_required_missing: list[str] = []  # missing required files tolerated by allow_missing
    case_drift: list[str] = []  # case fields where the manifest differs from the stored case


def _case_drift(case: Case, manifest: CaseManifest) -> list[str]:
    wanted = {
        "issuer_name": manifest.issuer_name,
        "issue_profile": manifest.issue_profile,
        "lifecycle_stage": manifest.lifecycle_stage,
        "as_of": to_naive_utc(manifest.as_of),
    }
    return [name for name, value in wanted.items() if getattr(case, name) != value]


def load_manifest(path: Path) -> CaseManifest:
    with open(path, encoding="utf-8") as f:
        return CaseManifest.model_validate(yaml.safe_load(f))


def _rel(base: Path, p: Path) -> str:
    return p.relative_to(base).as_posix()


def _read_sidecar(match: Path) -> dict | None:
    sidecar = match.with_name(match.name + ".meta.yaml")
    if not sidecar.is_file():
        return None
    try:
        with open(sidecar, encoding="utf-8") as f:
            extra = yaml.safe_load(f)
    except (yaml.YAMLError, OSError, UnicodeDecodeError):
        return None
    return extra if isinstance(extra, dict) else None


def _expand(base: Path, entry: ManifestDocument, report_missing: list[str], report_optional: list[str]):
    """Yield (file_path, meta) pairs for an entry; record missing files in the report lists."""
    if _is_glob(entry.path):
        matches = sorted(
            p for p in base.glob(entry.path) if p.is_file() and not p.name.endswith(".meta.yaml")
        )
    else:
        target = base / entry.path
        matches = [target] if target.is_file() else []
    if not matches:
        (report_optional if entry.optional else report_missing).append(entry.path)
        return
    for match in matches:
        if not entry.from_sidecar:
            yield match, entry.meta
            continue
        extra = _read_sidecar(match)
        if extra is None:
            report_missing.append(_rel(base, match))
            continue
        try:
            meta = DocumentMeta.model_validate(
                {
                    **entry.meta.model_dump(),
                    "retrieved_at": extra.get("retrieved_at"),
                    "source_url": extra.get("source_url"),
                }
            )
        except ValidationError as exc:
            logger.warning("Invalid sidecar for %s: %s", _rel(base, match), exc)
            report_missing.append(_rel(base, match))
            continue
        yield match, meta


def seed_case(
    session: Session, settings: Settings, manifest_path: Path, *, run_jobs: bool = True,
    allow_missing: bool = False,
) -> SeedReport:
    manifest = load_manifest(manifest_path)
    base = manifest_path.parent
    case = session.scalars(select(Case).where(Case.slug == manifest.slug)).first()
    drift: list[str] = []
    if case is not None:
        drift = _case_drift(case, manifest)  # reported, never applied
    else:
        case = create_case(
            session,
            slug=manifest.slug,
            issuer_name=manifest.issuer_name,
            issue_profile=manifest.issue_profile,
            lifecycle_stage=manifest.lifecycle_stage,
            as_of=manifest.as_of,
        )
        session.commit()

    missing_required: list[str] = []
    skipped_optional: list[str] = []
    new_ids: list[int] = []
    retried = 0
    for entry in manifest.documents:
        for file_path, meta in _expand(base, entry, missing_required, skipped_optional):
            sha = sha256_file(file_path)
            existing = session.scalars(
                select(Document).where(
                    Document.case_id == case.id,
                    Document.sha256 == sha,
                    Document.doc_type == meta.doc_type,
                )
            ).first()
            if existing is not None:
                if existing.parse_status in (ParseStatus.pending, ParseStatus.failed):
                    new_ids.append(existing.id)
                    retried += 1
                continue
            session.commit()  # end the read transaction before register_document's file I/O
            doc = register_document(session, settings, case, file_path, meta, entry.original_name)
            session.commit()
            new_ids.append(doc.id)

    if run_jobs:
        for doc_id in new_ids:
            run_ingest_job(session, settings, doc_id)
    skipped_required: list[str] = []
    if allow_missing:
        skipped_required, missing_required = missing_required, []
    return SeedReport(
        case_id=case.id,
        registered=len(new_ids) - retried,
        skipped_missing_optional=skipped_optional,
        missing_required=missing_required,
        skipped_required_missing=skipped_required,
        case_drift=drift,
    )

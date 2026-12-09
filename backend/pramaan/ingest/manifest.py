from datetime import datetime
from pathlib import Path

import yaml
from pydantic import BaseModel, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from pramaan.case_service import create_case
from pramaan.domain import IssueProfile, LifecycleStage
from pramaan.ingest.registry import DocumentMeta, register_document, sha256_file
from pramaan.models import Case, Document
from pramaan.pipeline.ingest_job import run_ingest_job
from pramaan.settings import Settings

_GLOB_CHARS = set("*?[")
_PLACEHOLDER_AT = datetime(1970, 1, 1)


def _is_glob(path: str) -> bool:
    return any(c in path for c in _GLOB_CHARS)


class ManifestDocument(BaseModel):
    path: str
    original_name: str | None = None
    optional: bool = False
    meta: DocumentMeta

    @model_validator(mode="before")
    @classmethod
    def _glob_snapshot_provenance_comes_from_sidecars(cls, data):
        if isinstance(data, dict) and _is_glob(str(data.get("path", ""))):
            meta = dict(data.get("meta") or {})
            if meta.get("doc_type") == "market_snapshot":
                meta.setdefault("retrieved_at", _PLACEHOLDER_AT)
                meta.setdefault("source_url", "sidecar")
                data = {**data, "meta": meta}
        return data


class CaseManifest(BaseModel):
    slug: str
    issuer_name: str
    issue_profile: IssueProfile
    lifecycle_stage: LifecycleStage
    as_of: datetime
    documents: list[ManifestDocument]


class SeedReport(BaseModel):
    case_id: int
    registered: int
    skipped_missing_optional: list[str]
    missing_required: list[str]


def load_manifest(path: Path) -> CaseManifest:
    with open(path, encoding="utf-8") as f:
        return CaseManifest.model_validate(yaml.safe_load(f))


def _rel(base: Path, p: Path) -> str:
    return p.relative_to(base).as_posix()


def _expand(base: Path, entry: ManifestDocument, report_missing: list[str], report_optional: list[str]):
    """Yield (file_path, meta) pairs for an entry; record missing files in the report lists."""
    if not _is_glob(entry.path):
        target = base / entry.path
        if target.is_file():
            yield target, entry.meta
        else:
            (report_optional if entry.optional else report_missing).append(entry.path)
        return
    matches = sorted(p for p in base.glob(entry.path) if p.is_file() and not p.name.endswith(".meta.yaml"))
    if not matches:
        (report_optional if entry.optional else report_missing).append(entry.path)
        return
    for match in matches:
        sidecar = match.with_name(match.name + ".meta.yaml")
        if not sidecar.is_file():
            report_missing.append(_rel(base, match))
            continue
        with open(sidecar, encoding="utf-8") as f:
            extra = yaml.safe_load(f) or {}
        meta = entry.meta.model_copy(
            update={
                "retrieved_at": extra.get("retrieved_at"),
                "source_url": extra.get("source_url"),
            }
        )
        try:
            meta = DocumentMeta.model_validate(meta.model_dump())
        except ValueError:
            report_missing.append(_rel(base, match))
            continue
        yield match, meta


def seed_case(
    session: Session, settings: Settings, manifest_path: Path, *, run_jobs: bool = True
) -> SeedReport:
    manifest = load_manifest(manifest_path)
    base = manifest_path.parent
    case = session.scalars(select(Case).where(Case.slug == manifest.slug)).first()
    if case is None:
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
                continue
            doc = register_document(session, settings, case, file_path, meta, entry.original_name)
            session.commit()
            new_ids.append(doc.id)

    if run_jobs:
        for doc_id in new_ids:
            run_ingest_job(session, settings, doc_id)
    return SeedReport(
        case_id=case.id,
        registered=len(new_ids),
        skipped_missing_optional=skipped_optional,
        missing_required=missing_required,
    )

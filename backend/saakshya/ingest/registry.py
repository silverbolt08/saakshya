import hashlib
import os
import shutil
import tempfile
from datetime import date
from pathlib import Path

import yaml
from pydantic import AwareDatetime, BaseModel, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from saakshya.audit import append_event
from saakshya.db import to_naive_utc
from saakshya.domain import Confidentiality, DocType, ParseStatus
from saakshya.models import Case, Document
from saakshya.settings import Settings

_CHUNK = 1024 * 1024


class DocumentMeta(BaseModel):
    doc_type: DocType
    source_owner: str
    confidentiality: Confidentiality
    version_label: str | None = None
    doc_date: date | None = None
    retrieved_at: AwareDatetime | None = None  # naive timestamps are rejected
    source_url: str | None = None
    is_synthetic: bool = False

    @model_validator(mode="after")
    def _snapshot_needs_provenance(self) -> "DocumentMeta":
        if self.doc_type == DocType.market_snapshot and (
            self.retrieved_at is None or not self.source_url
        ):
            raise ValueError("market_snapshot requires retrieved_at and source_url")
        return self


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(_CHUNK):
            h.update(chunk)
    return h.hexdigest()


def _store_original(src: Path, dest: Path, sha: str) -> None:
    """Copy src to dest atomically (temp file in the same dir, verify, os.replace).

    An existing dest is kept only if its checksum matches; a corrupt/partial one is replaced.
    """
    if dest.exists() and sha256_file(dest) == sha:
        return
    fd, tmp_name = tempfile.mkstemp(dir=dest.parent, prefix=f".{dest.name}.", suffix=".tmp")
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        shutil.copyfile(src, tmp)
        if sha256_file(tmp) != sha:
            raise OSError(f"copy of {src.name} into storage failed checksum verification")
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def _hierarchy_rank(settings: Settings, doc_type: DocType) -> int | None:
    with open(settings.config_dir / "source_hierarchy.yaml", encoding="utf-8") as f:
        ranks = yaml.safe_load(f)
    return ranks[doc_type.value]


def register_document(
    session: Session,
    settings: Settings,
    case: Case,
    file_path: Path,
    meta: DocumentMeta,
    original_name: str | None = None,
    actor: str = "system",
) -> Document:
    sha = sha256_file(file_path)
    originals = settings.storage_dir / "originals"
    originals.mkdir(parents=True, exist_ok=True)
    dest = originals / f"{sha}{file_path.suffix.lower()}"
    _store_original(file_path, dest, sha)

    existing = session.scalars(
        select(Document)
        .where(Document.case_id == case.id, Document.sha256 == sha, Document.duplicate_of.is_(None))
        .order_by(Document.id)
    ).first()

    doc = Document(
        case_id=case.id,
        doc_type=meta.doc_type,
        file_name=original_name or file_path.name,
        version_label=meta.version_label,
        doc_date=meta.doc_date,
        source_owner=meta.source_owner,
        confidentiality=meta.confidentiality,
        sha256=sha,
        storage_path=settings.storage_rel(dest),
        retrieved_at=to_naive_utc(meta.retrieved_at) if meta.retrieved_at else None,
        source_url=meta.source_url,
        hierarchy_rank=_hierarchy_rank(settings, meta.doc_type),
        parse_status=ParseStatus.parsed if existing else ParseStatus.pending,
        duplicate_of=existing.id if existing else None,
        is_synthetic=meta.is_synthetic,
    )
    session.add(doc)
    session.flush()
    append_event(
        session,
        case_id=case.id,
        actor=actor,
        action="register_duplicate" if existing else "register_document",
        entity_type="document",
        entity_id=str(doc.id),
        after={
            "sha256": sha,
            "file_name": doc.file_name,
            "doc_type": meta.doc_type.value,
            "duplicate_of": doc.duplicate_of,
        },
    )
    return doc

import shutil
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from saakshya.db import utc_now
from saakshya.domain import (
    Confidentiality,
    DocType,
    IssueProfile,
    LifecycleStage,
    ParseStatus,
)
from saakshya.ingest.registry import DocumentMeta, register_document, sha256_file
from saakshya.models import AuditEvent, Case

REPO_CONFIG = Path(__file__).resolve().parents[2] / "config"


@pytest.fixture(autouse=True)
def hierarchy_config(settings):
    settings.config_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy(REPO_CONFIG / "source_hierarchy.yaml", settings.config_dir)


@pytest.fixture
def case(session):
    c = Case(
        slug="tonbo",
        issuer_name="Tonbo",
        issue_profile=IssueProfile.mainboard,
        lifecycle_stage=LifecycleStage.pre_anchor,
        as_of=utc_now(),
    )
    session.add(c)
    session.commit()
    return c


def _meta(**kw):
    base = {
        "doc_type": DocType.rhp,
        "source_owner": "Issuer",
        "confidentiality": Confidentiality.public,
    }
    return DocumentMeta(**(base | kw))


def _src(tmp_path, name="a.pdf", data=b"%PDF-1.4 hello"):
    p = tmp_path / name
    p.write_bytes(data)
    return p


def test_register_stores_original_and_metadata(session, settings, case, tmp_path):
    src = _src(tmp_path)
    doc = register_document(session, settings, case, src, _meta())
    session.commit()
    assert doc.sha256 == sha256_file(src)
    stored = settings.storage_dir / "originals" / f"{doc.sha256}.pdf"
    assert stored.read_bytes() == src.read_bytes()
    assert doc.hierarchy_rank == 1
    assert doc.parse_status == ParseStatus.pending
    events = session.scalars(select(AuditEvent)).all()
    assert [e.action for e in events] == ["register_document"]


def test_duplicate_is_linked_not_copied(session, settings, case, tmp_path):
    first = register_document(session, settings, case, _src(tmp_path, "a.pdf"), _meta())
    second = register_document(session, settings, case, _src(tmp_path, "b.pdf"), _meta())
    session.commit()
    assert second.duplicate_of == first.id
    assert second.parse_status == ParseStatus.parsed
    assert len(list((settings.storage_dir / "originals").iterdir())) == 1
    actions = [e.action for e in session.scalars(select(AuditEvent)).all()]
    assert actions == ["register_document", "register_duplicate"]


def test_snapshot_requires_timestamp_and_url():
    with pytest.raises(ValidationError):
        DocumentMeta(
            doc_type=DocType.market_snapshot,
            source_owner="NSE",
            confidentiality=Confidentiality.public,
        )


def test_non_ascii_filename_preserved(session, settings, case, tmp_path):
    src = _src(tmp_path, "जनसत्ता विज्ञापन.pdf")
    doc = register_document(session, settings, case, src, _meta())
    assert doc.file_name == "जनसत्ता विज्ञापन.pdf"
    assert Path(doc.storage_path).name == f"{doc.sha256}.pdf"
    assert all(c in "0123456789abcdef" for c in Path(doc.storage_path).stem)


def test_retrieved_at_must_be_timezone_aware():
    from datetime import datetime

    with pytest.raises(ValidationError, match="timezone"):
        _meta(retrieved_at=datetime(2026, 10, 14, 18, 0))
    assert _meta(retrieved_at="2026-10-14T18:00:00+05:30").retrieved_at.utcoffset() is not None

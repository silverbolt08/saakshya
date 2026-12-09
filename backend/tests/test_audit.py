from datetime import datetime

from pramaan.audit import append_event, verify_chain
from pramaan.db import to_naive_utc


def test_chain_links_events(session):
    e1 = append_event(session, case_id=None, actor="system", action="create", entity_type="case", entity_id=1)
    e2 = append_event(
        session, case_id=None, actor="system", action="update", entity_type="case", entity_id=1,
        before={"x": 1}, after={"x": 2}, reason="fix",
    )
    assert e1.prev_hash == "0" * 64
    assert e2.prev_hash == e1.hash
    assert verify_chain(session).ok is True


def test_tampering_is_detected(session):
    append_event(session, case_id=None, actor="system", action="create", entity_type="case", entity_id=1)
    e2 = append_event(
        session, case_id=None, actor="system", action="update", entity_type="case", entity_id=1,
        after={"x": 2},
    )
    e2.after_json = '{"x": 999}'
    session.commit()
    report = verify_chain(session)
    assert report.ok is False and report.first_bad_event_id == e2.id


def test_chain_verifies_after_reload_and_case_filter(session):
    append_event(session, case_id=None, actor="system", action="a", entity_type="case", entity_id=1)
    append_event(session, case_id=None, actor="system", action="b", entity_type="case", entity_id=2)
    session.commit()
    session.expire_all()
    report = verify_chain(session)
    assert report.ok is True and report.checked == 2 and report.first_bad_event_id is None
    assert verify_chain(session, case_id=999).checked == 0


def test_to_naive_utc():
    aware = datetime.fromisoformat("2026-10-14T18:00:00+05:30")
    assert to_naive_utc(aware) == datetime(2026, 10, 14, 12, 30)
    assert to_naive_utc(aware).tzinfo is None
    naive = datetime(2026, 10, 14, 12, 30)
    assert to_naive_utc(naive) == naive

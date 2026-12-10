from datetime import datetime

from saakshya.audit import append_event, verify_chain
from saakshya.db import to_naive_utc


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


def test_concurrent_append_retries_instead_of_forking(engine, monkeypatch):
    from saakshya import audit
    from saakshya.db import make_session_factory

    factory = make_session_factory(engine)
    real_tail = audit._tail_hash
    fired = []

    def stale_tail(sess):
        tail = real_tail(sess)  # session B reads the tail...
        if not fired:
            fired.append(True)
            with factory() as a:  # ...then session A appends and commits first
                audit.append_event(a, case_id=None, actor="a", action="x", entity_type="case", entity_id=1)
                a.commit()
        return tail

    monkeypatch.setattr(audit, "_tail_hash", stale_tail)
    with factory() as b:
        eb = audit.append_event(b, case_id=None, actor="b", action="y", entity_type="case", entity_id=2)
        b.commit()
    assert fired
    with factory() as s:
        report = verify_chain(s)
        assert report.ok is True and report.checked == 2
        assert eb.prev_hash != "0" * 64


def test_append_event_as_first_statement_is_rolled_back(engine):
    from saakshya.db import make_session_factory
    from saakshya.models import AuditEvent

    factory = make_session_factory(engine)
    with factory() as s:
        append_event(s, case_id=None, actor="t", action="a", entity_type="x", entity_id=1)
        s.rollback()
    with factory() as s:
        assert s.query(AuditEvent).count() == 0

from datetime import UTC, datetime

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


def utc_now() -> datetime:
    """Current time as naive UTC (the storage convention; SQLite drops tzinfo)."""
    return datetime.now(UTC).replace(tzinfo=None)


def to_naive_utc(dt: datetime) -> datetime:
    """Aware datetimes are converted to UTC and stripped; naive ones are assumed UTC."""
    if dt.tzinfo is None:
        return dt
    return dt.astimezone(UTC).replace(tzinfo=None)


def iso_utc(dt: datetime | None) -> str | None:
    """Serialise a stored (naive UTC) datetime as UTC-aware ISO 8601 with offset."""
    return None if dt is None else dt.replace(tzinfo=UTC).isoformat()


class Base(DeclarativeBase):
    pass


SQLITE_BUSY_TIMEOUT_S = 30


def make_engine(db_url: str) -> Engine:
    is_sqlite = db_url.startswith("sqlite")
    connect_args = {"timeout": SQLITE_BUSY_TIMEOUT_S} if is_sqlite else {}
    engine = create_engine(db_url, connect_args=connect_args)
    if is_sqlite:

        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_conn, _record) -> None:
            # Disable pysqlite's legacy implicit transactions; SQLAlchemy emits BEGIN
            # itself (below), so SAVEPOINT/RELEASE never start or commit a transaction
            # on their own. See SQLAlchemy "Serializable isolation / Savepoints /
            # Transactional DDL" for pysqlite.
            dbapi_conn.isolation_level = None
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

        @event.listens_for(engine, "begin")
        def _sqlite_begin(conn) -> None:
            conn.exec_driver_sql("BEGIN")

    return engine


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


def init_db(engine: Engine) -> None:
    from saakshya import models  # noqa: F401  (register tables on Base.metadata)

    Base.metadata.create_all(engine)

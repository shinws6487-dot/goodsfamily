"""DB 연결 관리 (수업 21: database.py).

- engine: DB 와 연결하는 '전화선'
- SessionLocal: 요청 하나마다 여는 '통화' (작업 단위)
- get_db: FastAPI 가 요청마다 세션을 열고, 끝나면 닫아 주는 의존성(Depends)
"""
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import StaticPool

from .settings import settings


class Base(DeclarativeBase):
    """모든 ORM 모델(표)의 부모 클래스"""


def make_engine(url):
    is_sqlite = url.startswith("sqlite")
    kwargs = {"connect_args": {"check_same_thread": False}} if is_sqlite else {"pool_pre_ping": True}
    if url == "sqlite://":                            # 메모리 DB(테스트용): 연결을 하나만 써야 내용이 유지됨
        kwargs["poolclass"] = StaticPool
    engine = create_engine(url, **kwargs)
    if is_sqlite:                                     # SQLite 는 외래 키 규칙을 직접 켜야 함
        @event.listens_for(engine, "connect")
        def _fk_on(conn, _record):
            conn.execute("PRAGMA foreign_keys = ON")
    return engine


engine = make_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

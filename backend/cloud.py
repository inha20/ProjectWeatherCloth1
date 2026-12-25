"""오라클 DB 연결, DB 용량 차단, Firebase ID 토큰 검증. 환경 변수가 없으면 모두 꺼진다."""

import logging
import os
import threading
import time

from sqlalchemy import String, create_engine, text
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.types import TypeDecorator

logger = logging.getLogger(__name__)


# ── 오라클 DB ─────────────────────────────────────────
@compiles(String, "oracle")
def _oracle_varchar(type_, compiler, **kw):
    # 기본은 바이트 단위라 한글(3바이트)이 잘린다. 글자 단위로 만든다.
    return f"VARCHAR2({type_.length} CHAR)" if type_.length else compiler.visit_string(type_, **kw)


class EmptyString(TypeDecorator):
    """오라클은 ''를 NULL로 저장하므로 읽을 때 ''로 되돌린다."""

    impl = String
    cache_ok = True

    def process_result_value(self, value, dialect):
        return "" if value is None else value


def make_engine(url: str, **kwargs):
    """ORACLE_DSN이 있으면 오라클에, 없으면 url에 연결한다."""
    dsn = os.getenv("ORACLE_DSN")
    if not dsn:
        connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
        if not url.startswith("sqlite"):
            kwargs.setdefault("pool_pre_ping", True)  # 유휴 연결이 끊겨도 다시 연결
        return create_engine(url, connect_args=connect_args, **kwargs)
    args = {"user": os.environ["ORACLE_USER"], "password": os.environ["ORACLE_PASSWORD"], "dsn": dsn}
    wallet = os.getenv("ORACLE_WALLET_DIR")
    if wallet:
        args.update(config_dir=wallet, wallet_location=wallet,
                    wallet_password=os.environ["ORACLE_WALLET_PASSWORD"])
    # 무료 Autonomous DB는 동시 세션이 20개라 연결 수를 작게 잡는다.
    return create_engine("oracle+oracledb://", connect_args=args,
                         pool_size=5, max_overflow=0, pool_pre_ping=True, **kwargs)


# ── 용량 차단 ─────────────────────────────────────────
class QuotaGuard:
    """DB 사용량이 한도의 일정 비율 이상이면 blocked()가 True.

    오라클은 접속한 사용자의 테이블·인덱스, PostgreSQL은 데이터베이스 전체 크기를 센다.
    """

    QUERIES = {
        "oracle": "SELECT COALESCE(SUM(bytes), 0) FROM user_segments",
        "postgresql": "SELECT pg_database_size(current_database())",
    }

    def __init__(self, engine, interval: float = 60):
        self.engine = engine
        self.interval = interval
        self.quota = float(os.getenv("DB_QUOTA_GB", "20")) * 1024 ** 3
        self.percent = float(os.getenv("DB_BLOCK_PERCENT", "90"))
        self._blocked = False
        self._next = 0.0
        self._lock = threading.Lock()

    def used_bytes(self) -> int:
        with self.engine.connect() as conn:
            return int(conn.execute(text(self.QUERIES[self.engine.dialect.name])).scalar())

    def blocked(self) -> bool:
        if self.engine.dialect.name not in self.QUERIES:
            return False
        with self._lock:
            if time.monotonic() >= self._next:
                self._next = time.monotonic() + self.interval
                try:
                    self._blocked = self.used_bytes() >= self.quota * self.percent / 100
                except Exception:  # 조회 실패 시에는 직전 상태를 유지
                    logger.exception("DB 사용량을 확인하지 못했습니다")
            return self._blocked


BLOCKED_MESSAGE = "DB 사용량이 한도에 가까워 접속을 차단했습니다."


# ── Firebase 로그인 ───────────────────────────────────
def firebase_project() -> str:
    return os.getenv("FIREBASE_PROJECT_ID", "")


def verify_firebase_token(token: str) -> str:
    """유효한 ID 토큰이면 사용자 uid를 돌려주고, 아니면 ValueError."""
    from google.auth.transport import requests
    from google.oauth2 import id_token

    project = firebase_project()
    claims = id_token.verify_firebase_token(token, requests.Request(), audience=project)
    if not claims or claims.get("iss") != f"https://securetoken.google.com/{project}" or not claims.get("sub"):
        raise ValueError("invalid token")
    return claims["sub"]

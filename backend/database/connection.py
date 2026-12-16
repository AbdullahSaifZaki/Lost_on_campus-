"""One short, authenticated transaction per unit of work."""

import asyncio
import hmac
import os
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from functools import lru_cache
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import jwt
import psycopg
from psycopg_pool import AsyncConnectionPool

# Each FastAPI instance owns its pool. Standalone async callers have no lifespan.
request_pool: ContextVar[AsyncConnectionPool | None] = ContextVar(
    "request_pool", default=None
)


request_verifier: ContextVar[Callable[[str], str] | None] = ContextVar(
    "request_verifier", default=None
)


@lru_cache(maxsize=1)
def _keys(issuer: str) -> jwt.PyJWKClient:
    url = urlsplit(issuer)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username
        or url.path != "/"
        or url.query
        or url.fragment
    ):
        raise ValueError("AUTH0_ISSUER must be the HTTPS tenant origin ending in /")
    return jwt.PyJWKClient(issuer + ".well-known/jwks.json", timeout=5)


def _subject(token: str) -> str:
    issuer = os.environ["AUTH0_ISSUER"]
    audience = os.environ["AUTH0_AUDIENCE"]
    if not audience:
        raise PermissionError("Missing audience")
    if not token or len(token) > 16384:
        raise jwt.InvalidTokenError("Invalid access token")
    key = _keys(issuer).get_signing_key_from_jwt(token).key
    claims = jwt.decode(
        token,
        key,
        algorithms=["RS256"],
        audience=audience,
        issuer=issuer,
        options={"require": ["exp", "iat", "sub", "iss", "aud"]},
    )
    subject = claims["sub"]
    if (
        not isinstance(subject, str)
        or not subject.strip()
        or len(subject) > 255
        or "\x00" in subject
    ):
        raise PermissionError("Invalid access token subject")
    return subject


def _options(*, worker: bool) -> dict[str, Any]:
    host = os.environ["DB_HOST"]
    local = host in ("127.0.0.1", "::1") or host.startswith("/")
    user = "loc_worker" if worker else "loc_app"
    password = os.environ["WORKER_DB_PASSWORD" if worker else "APP_DB_PASSWORD"]
    if not password:
        raise ValueError("Database password required")
    return {
        "host": host,
        "port": int(os.environ.get("DB_PORT", "5432")),
        "dbname": os.environ["POSTGRES_DB"],
        "user": user,
        "password": password,
        "connect_timeout": 5,
        "sslmode": "disable" if local else "verify-full",
        "options": "-c statement_timeout=10000 -c lock_timeout=3000 "
        "-c idle_in_transaction_session_timeout=15000 -c timezone=UTC",
    }


def _sign(payload: str) -> str:
    key = bytes.fromhex(os.environ["CONTEXT_KEY"])
    return hmac.digest(key, payload.encode(), "sha256").hex()


_SET_ACTOR = "select set_config('loc.sub',%s,true),set_config('loc.signature',%s,true)"
_APPROVE = "select campus.approve_revision(%s,%s,%s,%s,%s)"


@contextmanager
def _transaction(*, worker: bool) -> Iterator[psycopg.Connection]:
    options = _options(worker=worker)
    with psycopg.connect(**options) as conn, conn.transaction():
        role = conn.execute("select current_user").fetchone()
        if not role or role[0] != options["user"]:
            raise PermissionError("Unexpected database role")
        yield conn


@contextmanager
def app_transaction(access_token: str) -> Iterator[psycopg.Connection]:
    """Accept the encoded Auth0 API access token, without the Bearer prefix."""
    subject = _subject(access_token)
    with _transaction(worker=False) as conn:
        xid = _transaction_id(conn)
        signature = _sign(f"{xid}:{subject}")
        conn.execute(_SET_ACTOR, (subject, signature))
        actor = conn.execute("select campus.actor_id()").fetchone()
        if not actor or actor[0] is None:
            raise PermissionError("No active campus account")
        yield conn


@contextmanager
def worker_transaction() -> Iterator[psycopg.Connection]:
    """Claim and finish in separate transactions, outside provider requests."""
    with _transaction(worker=True) as conn:
        yield conn


def _transaction_id(conn: psycopg.Connection) -> str:
    row = conn.execute("select pg_current_xact_id()").fetchone()
    if not row:
        raise PermissionError("Transaction required")
    return str(row[0])


def approve_revision(
    conn: psycopg.Connection,
    report_id: UUID,
    revision_id: UUID,
    edit_version: int,
    *,
    cleared_text: str | None,
) -> UUID:
    """Sign only the backend's privacy-filtered payload after human review.

    Pass None when no matching input has cleared review. Never bind cleared_text
    to a request field or fall back to the original description.
    """
    signature = None
    if cleared_text is not None:
        xid = _transaction_id(conn)
        signature = _input_signature(xid, revision_id, edit_version, cleared_text)
    recorded = conn.execute(
        _APPROVE,
        (report_id, revision_id, edit_version, cleared_text, signature),
    ).fetchone()
    if not recorded or not isinstance(recorded[0], UUID):
        raise RuntimeError("Missing approval receipt")
    return recorded[0]


def _input_signature(
    xid: str, revision_id: UUID, edit_version: int, cleared_text: str
) -> str:
    return _sign(f"input:{xid}:{revision_id}:{edit_version}:{cleared_text}")


def create_app_pool() -> AsyncConnectionPool:
    # The loc_app role allows 30 sessions across all processes. Grow on demand.
    return AsyncConnectionPool(
        kwargs=_options(worker=False),
        min_size=0,
        max_size=8,
        max_waiting=128,
        timeout=5,
        open=False,
        check=AsyncConnectionPool.check_connection,
    )


@asynccontextmanager
async def async_app_transaction(
    access_token: str,
) -> AsyncIterator[psycopg.AsyncConnection]:
    """Native async transaction with the same signed actor context as app_transaction."""
    # PyJWT's JWKS fetch is synchronous and already has a network timeout.
    subject = await asyncio.to_thread(request_verifier.get() or _subject, access_token)
    pool = request_pool.get()
    connection = (
        pool.connection()
        if pool is not None
        else await psycopg.AsyncConnection.connect(**_options(worker=False))
    )
    # Always start a new transaction. The signed actor settings are transaction-local.
    async with connection as conn, conn.transaction():
        cursor = await conn.execute("select current_user, pg_current_xact_id()")
        row = await cursor.fetchone()
        if not row or row[0] != "loc_app":
            raise PermissionError("Unexpected database role")
        await conn.execute(_SET_ACTOR, (subject, _sign(f"{row[1]}:{subject}")))
        cursor = await conn.execute("select campus.actor_id()")
        actor = await cursor.fetchone()
        if not actor or actor[0] is None:
            raise PermissionError("No active campus account")
        yield conn


async def async_approve_revision(
    conn: psycopg.AsyncConnection,
    report_id: UUID,
    revision_id: UUID,
    edit_version: int,
    *,
    cleared_text: str | None,
) -> None:
    """Use the same version-bound signature and SQL transaction as approve_revision."""
    signature = None
    if cleared_text is not None:
        cursor = await conn.execute("select pg_current_xact_id()")
        row = await cursor.fetchone()
        if not row:
            raise PermissionError("Transaction required")
        signature = _input_signature(row[0], revision_id, edit_version, cleared_text)
    await conn.execute(
        _APPROVE, (report_id, revision_id, edit_version, cleared_text, signature)
    )

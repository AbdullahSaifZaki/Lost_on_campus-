"""Process one due embedding job outside LangGraph.

From the repository root with the virtual environment activated, set DB_HOST,
POSTGRES_DB, DB_PORT and WORKER_DB_PASSWORD for the installed foundation.
Set OPENAI_API_KEY for the configured provider. EMBEDDING_MODEL must match
the queue model and EMBEDDING_TIMEOUT_SECONDS defaults to 10. Run:

    python -m backend.database.embedding_worker --once

For a disposable local database with synthetic revisions only, set
LOC_DATABASE_TEST=1 and run:

    python -m backend.database.embedding_worker --once --stub

The stub writes a fixed unit vector. See tests.test_matching for the ranking
fixture with distinct vectors. Neither command prints the job or its input.
The database must accept PROVIDER_PERMANENT before running a live worker.
"""

import argparse
import os
from typing import Literal

import openai
import psycopg

from backend.database.connection import worker_transaction
from backend.services.embeddings import (
    FOUNDATION_DIMENSIONS,
    EmbeddingError,
    EmbeddingSettings,
    Provider,
    embed,
    openai_provider,
)


def process_one(
    provider: Provider, settings: EmbeddingSettings
) -> Literal["unclaimed", "discarded", "recorded"]:
    """Let the database own leases, retries, terminal failures and revision checks."""
    if settings.dimensions != FOUNDATION_DIMENSIONS:
        raise ValueError("Worker dimensions do not match the database schema.")
    with worker_transaction() as db:
        job = db.execute("select * from campus.claim_embedding()").fetchone()
        if job is None:
            # Claim may also have finalized a job with no safe input or attempts left.
            return "unclaimed"
        revision_id, token, model, text, _attempt = job
        if model != settings.model:
            # Roll back the claim and attempt count on worker misconfiguration.
            raise ValueError("Worker model does not match the queued model.")

    vector = failure = None
    try:
        vector = embed(text, provider, settings)
    except EmbeddingError as exc:
        failure = exc.code

    try:
        with worker_transaction() as db:
            db.execute(
                "select campus.finish_embedding(%s, %s, %s::real[], %s)",
                (revision_id, token, vector, failure),
            )
    except psycopg.errors.CheckViolation:
        # PostgreSQL constraint details can include the entire job row.
        if failure == "PROVIDER_PERMANENT":
            raise RuntimeError("Database rejected PROVIDER_PERMANENT.") from None
        raise
    except psycopg.errors.RaiseException as exc:
        if exc.diag.message_primary in ("obsolete job", "invalid or expired claim"):
            return "discarded"
        raise
    return "recorded"


def _stub(text: str, settings: EmbeddingSettings) -> list[float]:
    return [1.0] + [0.0] * (settings.dimensions - 1)


def main() -> None:
    parser = argparse.ArgumentParser(description="Process one due embedding job.")
    parser.add_argument("--once", action="store_true", required=True)
    parser.add_argument("--stub", action="store_true", help="Local synthetic jobs only")
    args = parser.parse_args()
    host = os.getenv("DB_HOST", "")
    local = host in ("127.0.0.1", "::1") or (
        host.startswith("/") and host == os.getenv("LOC_TEST_SOCKET")
    )
    if args.stub and (os.getenv("LOC_DATABASE_TEST") != "1" or not local):
        parser.error("--stub requires an isolated local test database")
    if not args.stub and not os.getenv("OPENAI_API_KEY", "").strip():
        raise SystemExit("Embedding worker unavailable.")

    try:
        defaults = EmbeddingSettings()
        settings = EmbeddingSettings(
            model=os.getenv("EMBEDDING_MODEL", defaults.model),
            timeout=float(os.getenv("EMBEDDING_TIMEOUT_SECONDS", defaults.timeout)),
        )
        if args.stub:
            outcome = process_one(_stub, settings)
        else:
            with openai.OpenAI(timeout=settings.timeout) as client:
                outcome = process_one(openai_provider(client), settings)
    except (KeyError, ValueError, RuntimeError, psycopg.Error, openai.OpenAIError):
        raise SystemExit("Embedding worker unavailable.") from None
    print(outcome)


if __name__ == "__main__":
    main()

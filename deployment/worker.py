"""Poll one job at a time. Do not claim jobs without a provider key."""

import os
import time
from pathlib import Path

import openai

from backend.database.embedding_worker import EmbeddingSettings, openai_provider, process_one


def main():
    settings = EmbeddingSettings()
    heartbeat = Path("/tmp/worker-ok")
    if not os.getenv("OPENAI_API_KEY", "").strip():
        raise SystemExit("Configure the embedding provider before starting the worker.")
    with openai.OpenAI(timeout=settings.timeout, max_retries=0) as client:
        provider = openai_provider(client)
        while True:
            try:
                outcome = process_one(provider, settings)
            except Exception as exc:
                # Avoid exposing connection details or provider payloads.
                print("Worker failed:", type(exc).__name__)
                time.sleep(15)
                continue
            heartbeat.touch()
            if outcome == "unclaimed":
                time.sleep(10)


if __name__ == "__main__":
    main()

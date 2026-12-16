"""Offline word overlap for showcasing the matching queue."""
import hashlib
import os
import re
import time
from pathlib import Path

from backend.database.embedding_worker import EmbeddingSettings, process_one


def word_vector(text, settings):
    vector = [0.0] * settings.dimensions
    for line in text.casefold().splitlines():
        for word in re.findall(r"\w+", line.partition(": ")[-1]):
            index = int.from_bytes(hashlib.sha256(word.encode()).digest()[:4]) % len(vector)
            vector[index] = 1.0
    return vector


if __name__ == "__main__":
    if os.environ["POSTGRES_DB"] != "campus_demo":
        raise SystemExit("Demo database required")
    settings = EmbeddingSettings()
    while True:
        result = process_one(word_vector, settings)
        Path("/tmp/worker-ok").touch()
        if result == "unclaimed":
            time.sleep(2)

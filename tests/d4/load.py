"""Serve the real application on an ephemeral loopback port for Locust."""

import asyncio
from contextlib import ExitStack
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from threading import Thread
import time

import uvicorn

from backend.main import create_app
from backend.schemas import ExtractionResult
from backend.services.reports import ReportAdapters
from backend.workflow.graph import WorkflowNodes
from backend.workflow.normalizer import normalize_item
from backend.workflow.validator import validate_report
from tests.d4.identity import Identities
from tests.test_database import admin

FIXTURES = Path("tests/fixtures")
EXPECTED = json.loads((FIXTURES / "lost_draft.json").read_text())["editable"]
RESULT = ExtractionResult.model_validate_json((FIXTURES / "extraction_success.json").read_bytes())


async def extract(evidence, *, max_output_tokens):
    if evidence.description != EXPECTED["description"]:
        raise ValueError("Unexpected load fixture")
    return RESULT


def main():
    if os.getenv("D4_ISOLATED") != "1" or os.getenv("DB_HOST") != "127.0.0.1":
        raise SystemExit("Use the isolated D4 runner")
    driver = Path(sys.prefix) / "load" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    driver = Path(os.getenv("D4_DRIVER", str(driver))).resolve()
    admin("insert into campus.users(auth0_sub) select 'load-' || i from generate_series(1,50) i")
    app = create_app(
        WorkflowNodes(extract, normalize_item, validate_report),
        adapters=ReportAdapters(permit_description=lambda text: text if text == EXPECTED["description"] else None),
    )
    with ExitStack() as stack:
        identities = Identities(stack.enter_context)
        tokens = [identities.sign(f"load-{i}") for i in range(1, 51)]
        listener = stack.enter_context(socket.socket())
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="error", ws="none"))
        thread = Thread(target=lambda: asyncio.run(server.serve(sockets=[listener]),
                                                     loop_factory=asyncio.SelectorEventLoop), daemon=True)
        thread.start()
        try:
            for _ in range(200):
                if server.started:
                    break
                time.sleep(0.05)
            if not server.started:
                raise RuntimeError("Local API failed to start")
            env = {k: v for k, v in os.environ.items() if not k.endswith("PASSWORD") and k != "CONTEXT_KEY"}
            # No credentials in argv, evidence or Locust request names.
            rc = subprocess.run([str(driver), "tests/d4/locustfile.py", str(port)], env=env,
                                input=json.dumps(tokens), text=True).returncode
            print("Committed synthetic drafts including ramp and drain:",
                  admin("select count(*) from campus.draft_requests"))
            return rc
        finally:
            server.should_exit = True
            thread.join(timeout=15)


if __name__ == "__main__":
    sys.exit(main())

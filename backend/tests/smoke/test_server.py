"""Start the real uvicorn server as a separate process and call it over HTTP."""

import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from tests.conftest import closed_port

pytestmark = pytest.mark.integration


def test_server_process_starts_and_reports_healthy(real_urls: tuple[str, str]) -> None:
    port = closed_port()
    env = os.environ | {"DATABASE_URL": real_urls[0], "REDIS_URL": real_urls[1], "APP_ENV": "test"}
    command = [sys.executable, "-m", "uvicorn", "app.main:create_app", "--factory"]
    process = subprocess.Popen(
        [*command, "--host", "127.0.0.1", "--port", str(port)],
        cwd=Path(__file__).parents[2],
        env=env,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 20
        while True:
            try:
                live = httpx.get(f"{base}/health/live", timeout=2)
                break
            except httpx.TransportError:
                assert process.poll() is None, "server exited during startup"
                assert time.monotonic() < deadline, "server did not start in time"
                time.sleep(0.2)
        assert live.status_code == 200
        assert httpx.get(f"{base}/health/ready", timeout=5).status_code == 200
    finally:
        process.terminate()
        process.wait(timeout=10)

"""Deployment contract tests for remote ML environment propagation."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest


REPO_ROOT = Path(__file__).resolve().parents[2]
COMPOSE_FILE = REPO_ROOT / "docker" / "docker-compose.yml"


@pytest.mark.skipif(shutil.which("docker") is None, reason="Docker CLI unavailable")
def test_compose_passes_remote_ml_config_to_api_and_worker() -> None:
    """Dropping either value makes the base worker select broken local inference."""
    remote_uri = "http://ml-service:8001"
    remote_token = "compose-contract-token"
    env = {
        **os.environ,
        "POSTGRES_PASSWORD": "compose-contract-password",
        "FRAMEWISE_ML_REMOTE_URI": remote_uri,
        "FRAMEWISE_ML_REMOTE_TOKEN": remote_token,
    }

    result = subprocess.run(
        [
            "docker",
            "compose",
            "-f",
            os.fspath(COMPOSE_FILE),
            "config",
            "--format",
            "json",
        ],
        check=True,
        capture_output=True,
        env=env,
        text=True,
    )
    services = json.loads(result.stdout)["services"]

    for service_name in ("api", "worker"):
        service_env = services[service_name]["environment"]
        assert service_env["FRAMEWISE_ML_REMOTE_URI"] == remote_uri
        assert service_env["FRAMEWISE_ML_REMOTE_TOKEN"] == remote_token


@pytest.mark.skipif(shutil.which("docker") is None, reason="Docker CLI unavailable")
def test_postgres_preloads_query_observability_modules() -> None:
    env = {**os.environ, "POSTGRES_PASSWORD": "compose-contract-password"}
    result = subprocess.run(
        ["docker", "compose", "-f", os.fspath(COMPOSE_FILE), "config", "--format", "json"],
        check=True,
        capture_output=True,
        env=env,
        text=True,
    )
    db = json.loads(result.stdout)["services"]["db"]
    command = " ".join(db["command"])
    assert "shared_preload_libraries=pg_stat_statements,auto_explain" in command
    assert "auto_explain.log_min_duration=500ms" in command

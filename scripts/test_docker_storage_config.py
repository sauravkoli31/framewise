#!/usr/bin/env python3
"""Verify that Docker Compose honors the host storage-root contract."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
COMPOSE_FILE = ROOT / "docker" / "docker-compose.yml"
ARTIFACTS_DIR = (Path(tempfile.gettempdir()) / "framewise-artifacts-contract").resolve()
POSTGRES_DIR = (Path(tempfile.gettempdir()) / "framewise-postgres-contract").resolve()


def _render_compose() -> dict:
    env = os.environ.copy()
    env.update(
        {
            "FRAMEWISE_ARTIFACTS_DIR": str(ARTIFACTS_DIR),
            "FRAMEWISE_POSTGRES_DIR": str(POSTGRES_DIR),
            "MEDIA_DIR": str(ROOT / "fixtures"),
            "POSTGRES_PASSWORD": "storage-contract-test",
        }
    )
    result = subprocess.run(
        [
            "docker",
            "compose",
            "-f",
            str(COMPOSE_FILE),
            "config",
            "--format",
            "json",
        ],
        cwd=ROOT / "docker",
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout)


def _mount_for(service: dict, target: str) -> dict:
    return next(volume for volume in service["volumes"] if volume["target"] == target)


def main() -> None:
    config = _render_compose()
    services = config["services"]

    expected_artifacts = str(ARTIFACTS_DIR)
    for service_name in ("api", "worker"):
        mount = _mount_for(services[service_name], "/data")
        assert mount["type"] == "bind", (service_name, mount)
        assert mount["source"] == expected_artifacts, (service_name, mount)

        storage_dependency = services[service_name]["depends_on"]["storage-init"]
        assert storage_dependency["condition"] == "service_completed_successfully"

    init_mount = _mount_for(services["storage-init"], "/data")
    assert init_mount["type"] == "bind", init_mount
    assert init_mount["source"] == expected_artifacts, init_mount
    assert services["storage-init"]["user"] == "0:0"

    postgres_mount = _mount_for(services["db"], "/var/lib/postgresql")
    assert postgres_mount["type"] == "bind", postgres_mount
    assert postgres_mount["source"] == str(POSTGRES_DIR), postgres_mount


if __name__ == "__main__":
    main()

"""CLI startup must not construct the web app or require its deployment settings."""

from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from sqlalchemy import create_engine

from app.models import AppSetting, Base, Product


BACKEND_DIRECTORY = Path(__file__).resolve().parents[1]


@pytest.fixture(params=["malformed", "missing"])
def deployment_environment(request):
    environment = os.environ.copy()
    environment["VERCEL"] = "1"
    if request.param == "malformed":
        environment["DATABASE_URL"] = "intentionally-invalid-test-url"
    else:
        environment.pop("DATABASE_URL", None)
    return environment


@pytest.fixture
def saved_inventory(tmp_path):
    source = tmp_path / "preview-source.db"
    # Build the source without importing app.main, so the subprocess test cannot
    # accidentally rely on an already initialized web app or cached module.
    engine = create_engine(f"sqlite:///{source.as_posix()}")
    try:
        Base.metadata.create_all(engine)
        with engine.begin() as connection:
            connection.execute(Product.__table__.insert(), {
                "name": "Saved product", "price_cents": 12345,
                "quantity": 4, "min_threshold": 5,
            })
            connection.execute(AppSetting.__table__.insert(), {
                "key": "demo_seed_v1", "value": "complete",
            })
    finally:
        engine.dispose()
    return source


def run_migration(arguments, environment):
    return subprocess.run(
        [sys.executable, "-m", "app.migrate_sqlite", *arguments],
        cwd=BACKEND_DIRECTORY, env=environment, capture_output=True,
        text=True, timeout=30, check=False,
    )


def test_help_ignores_unrelated_or_missing_cloud_database(deployment_environment):
    result = run_migration(["--help"], deployment_environment)
    assert result.returncode == 0, result.stderr
    assert "--source" in result.stdout
    assert "--target-env" in result.stdout
    assert "Traceback" not in result.stderr


def test_preview_needs_no_target_and_preserves_source(saved_inventory, deployment_environment):
    before_hash = sha256(saved_inventory.read_bytes()).hexdigest()
    result = run_migration(["--source", str(saved_inventory)], deployment_environment)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["preview"] == {"products": 1, "activity": 0, "app_settings": 1}
    assert payload["id_high_water"] == {"products": 1, "activity": 0}
    assert payload["target_contacted"] is False
    assert payload["source_modified"] is False
    assert sha256(saved_inventory.read_bytes()).hexdigest() == before_hash

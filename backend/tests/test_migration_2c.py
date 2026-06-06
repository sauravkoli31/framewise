import subprocess, sys
from pathlib import Path
from sqlalchemy import create_engine, inspect

BACKEND = Path(__file__).resolve().parents[1]
ALEMBIC = [sys.executable, "-m", "alembic"]


def test_action_log_and_ignored_present(tmp_path):
    db = tmp_path / "m.db"
    subprocess.run([*ALEMBIC, "-x", f"url=sqlite:///{db}", "upgrade", "head"], cwd=BACKEND, check=True)
    insp = inspect(create_engine(f"sqlite:///{db}"))
    assert "action_log" in insp.get_table_names()
    cols = {c["name"] for c in insp.get_columns("faces")}
    assert "ignored" in cols

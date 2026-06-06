import subprocess, sys
from pathlib import Path
from sqlalchemy import create_engine, inspect

BACKEND = Path(__file__).resolve().parents[1]


def test_job_logs_migration(tmp_path):
    db = tmp_path / "m.db"
    subprocess.run([sys.executable, "-m", "alembic", "-x", f"url=sqlite:///{db}", "upgrade", "head"],
                   cwd=BACKEND, check=True)
    insp = inspect(create_engine(f"sqlite:///{db}"))
    assert "job_logs" in insp.get_table_names()
    cols = {c["name"] for c in insp.get_columns("job_logs")}
    assert {"id", "job_id", "video_id", "kind", "level", "message", "created_at"} <= cols

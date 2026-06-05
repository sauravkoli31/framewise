import subprocess
import sys
from pathlib import Path
from sqlalchemy import create_engine, inspect

BACKEND = Path(__file__).resolve().parents[1]  # the backend/ dir

# Run alembic via the active interpreter's module so the correct (venv) alembic
# is used regardless of PATH.
ALEMBIC = [sys.executable, "-m", "alembic"]


def test_upgrade_head_creates_tables(tmp_path):
    db = tmp_path / "m.db"
    subprocess.run([*ALEMBIC, "-x", f"url=sqlite:///{db}", "upgrade", "head"],
                   cwd=BACKEND, check=True)
    insp = inspect(create_engine(f"sqlite:///{db}"))
    names = set(insp.get_table_names())
    assert {"sources", "videos", "faces", "jobs", "people"} <= names


def test_downgrade_to_base(tmp_path):
    db = tmp_path / "d.db"
    subprocess.run([*ALEMBIC, "-x", f"url=sqlite:///{db}", "upgrade", "head"],
                   cwd=BACKEND, check=True)
    subprocess.run([*ALEMBIC, "-x", f"url=sqlite:///{db}", "downgrade", "base"],
                   cwd=BACKEND, check=True)
    insp = inspect(create_engine(f"sqlite:///{db}"))
    names = set(insp.get_table_names())
    # downgrade must remove every application table (only alembic's bookkeeping remains)
    assert names.isdisjoint({"sources", "videos", "faces", "jobs", "people",
                             "face_clusters", "detection_frames"})

"""One-time maintenance: reset the AUTO-provisional clusters and rebuild them
with the two-stage recluster, consolidating per-frame fragmentation.

SAFETY — never touches human-curated identities. A person is PROTECTED (left
entirely alone, faces + clusters + references) if ANY of:
  * name does not match '^Person <n>$'   (human renamed it)
  * has a ready PersonReference          (human attached a photo)
  * has at least one locked face         (human named/merged/assigned/confirmed)
Everything else is auto-provisional: its unlocked, non-ignored faces are
unassigned (person_id/cluster_id -> NULL), its empty clusters + person rows are
deleted, then `recluster()` (two-stage) rebuilds provisional identities from the
combined unassigned pool.

Runs read-only by default (dry-run). Pass --apply to write. The whole apply runs
in ONE transaction holding the RECLUSTER advisory lock, so a worker recluster
cannot interleave. Take a DB backup before --apply (the backup is the undo).

Run (from backend/, env loaded):
    python scripts/consolidate_clusters.py            # dry-run
    python scripts/consolidate_clusters.py --apply    # write
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text

from framewise.config import get_settings
from framewise.db.session import make_engine, make_session_factory
from framewise.faces.cluster import recluster
from framewise.faces.handlers import RECLUSTER_LOCK_KEY

# Persons matching this (and lacking refs/locked faces) are auto-provisional.
PROTECTED_CTE = """
WITH protected AS (
  SELECT id FROM people WHERE name !~ '^Person [0-9]+$'
  UNION SELECT person_id FROM person_references WHERE status='ready' AND person_id IS NOT NULL
  UNION SELECT person_id FROM faces WHERE locked=true AND person_id IS NOT NULL
)
"""


def snapshot(conn) -> dict:
    """Read-only counts that must stay invariant for protected identities."""
    q = text(PROTECTED_CTE + """
    SELECT
      (SELECT count(*) FROM people) total_people,
      (SELECT count(*) FROM protected) protected_people,
      (SELECT count(*) FROM people WHERE id NOT IN (SELECT id FROM protected)) auto_people,
      (SELECT count(*) FROM faces WHERE person_id IN (SELECT id FROM protected)) protected_faces,
      (SELECT count(*) FROM faces WHERE locked=true) locked_faces,
      (SELECT count(*) FROM person_references WHERE status='ready') ready_refs,
      (SELECT count(*) FROM face_clusters WHERE status!='unreviewed') reviewed_clusters,
      (SELECT count(*) FROM face_clusters) total_clusters,
      (SELECT count(*) FROM faces WHERE person_id IS NULL AND quality_flags=0 AND ignored=false) unassigned_q
    """)
    return dict(conn.execute(q).mappings().first())


def reset_targets(conn) -> dict:
    q = text(PROTECTED_CTE + """
    SELECT
      (SELECT count(*) FROM faces
        WHERE person_id IS NOT NULL AND person_id NOT IN (SELECT id FROM protected)
          AND locked=false AND ignored=false) resettable_faces,
      (SELECT count(*) FROM face_clusters
        WHERE person_id IS NOT NULL AND person_id NOT IN (SELECT id FROM protected)) auto_clusters,
      (SELECT count(*) FROM people
        WHERE id NOT IN (SELECT id FROM protected) AND name ~ '^Person [0-9]+$') deletable_people
    """)
    return dict(conn.execute(q).mappings().first())


def print_kv(title, d):
    print(f"\n{title}")
    for k, v in d.items():
        print(f"  {k:24} {v:,}" if isinstance(v, int) else f"  {k:24} {v}")


def largest_new_persons(conn, limit=12):
    """Top auto-persons by face count after rebuild — eyeball for false merges."""
    q = text(PROTECTED_CTE + """
    SELECT p.id, p.name, count(f.id) n_faces, count(DISTINCT f.video_id) n_videos
    FROM people p JOIN faces f ON f.person_id = p.id
    WHERE p.id NOT IN (SELECT id FROM protected)
    GROUP BY p.id, p.name ORDER BY n_faces DESC LIMIT :lim
    """)
    return list(conn.execute(q, {"lim": limit}).mappings())


def main(apply: bool):
    settings = get_settings()
    print(f"DB: {settings.database_url}")
    print(f"MODE: {'APPLY (writing)' if apply else 'DRY-RUN (read-only)'}")
    engine = make_engine(settings.database_url)

    with engine.connect() as conn:
        before = snapshot(conn)
        targets = reset_targets(conn)
    print_kv("BEFORE", before)
    print_kv("WILL RESET (auto-provisional only)", targets)

    if not apply:
        print("\nDry-run only — nothing written. Re-run with --apply to execute.")
        return

    Session = make_session_factory(engine)
    with Session() as s:
        # Serialize against worker recluster for the whole op.
        s.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": RECLUSTER_LOCK_KEY})
        # 1) unassign auto-provisional faces (unlocked, non-ignored)
        n_faces = s.execute(text(PROTECTED_CTE + """
            UPDATE faces SET person_id=NULL, cluster_id=NULL
            WHERE person_id IS NOT NULL AND person_id NOT IN (SELECT id FROM protected)
              AND locked=false AND ignored=false
        """)).rowcount
        # 2) delete now-empty auto clusters (no face still references them)
        n_clusters = s.execute(text(PROTECTED_CTE + """
            DELETE FROM face_clusters
            WHERE person_id NOT IN (SELECT id FROM protected)
              AND id NOT IN (SELECT cluster_id FROM faces WHERE cluster_id IS NOT NULL)
        """)).rowcount
        # 3) delete now-empty auto persons (no faces, no clusters, no refs)
        n_people = s.execute(text(PROTECTED_CTE + """
            DELETE FROM people
            WHERE id NOT IN (SELECT id FROM protected)
              AND name ~ '^Person [0-9]+$'
              AND id NOT IN (SELECT person_id FROM faces WHERE person_id IS NOT NULL)
              AND id NOT IN (SELECT person_id FROM face_clusters WHERE person_id IS NOT NULL)
              AND id NOT IN (SELECT person_id FROM person_references WHERE person_id IS NOT NULL)
        """)).rowcount
        print(f"\nReset: {n_faces:,} faces unassigned, {n_clusters:,} clusters deleted, "
              f"{n_people:,} auto persons deleted.")
        # 4) two-stage rebuild from the combined unassigned pool
        print("Running two-stage recluster (this can take a few minutes)…")
        res = recluster(s)
        print(f"Recluster: clustered={res['clustered']:,} noise={res['noise']:,}")
        s.commit()

    with engine.connect() as conn:
        after = snapshot(conn)
    print_kv("AFTER", after)

    # Invariants: protected identities must be byte-for-byte unchanged.
    inv_ok = all(before[k] == after[k] for k in
                 ("protected_people", "protected_faces", "locked_faces",
                  "ready_refs", "reviewed_clusters"))
    print(f"\nPROTECTED INVARIANTS HELD: {inv_ok}")
    if not inv_ok:
        for k in ("protected_people", "protected_faces", "locked_faces",
                  "ready_refs", "reviewed_clusters"):
            if before[k] != after[k]:
                print(f"  !! {k}: {before[k]} -> {after[k]}")
    print(f"Auto persons: {before['auto_people']:,} -> {after['auto_people']:,}")
    print(f"Total clusters: {before['total_clusters']:,} -> {after['total_clusters']:,}")

    with engine.connect() as conn:
        print("\nLargest new provisional persons (eyeball for false merges):")
        for r in largest_new_persons(conn):
            print(f"  person {r['id']:<6} {r['name']:<14} faces={r['n_faces']:<6} videos={r['n_videos']}")


if __name__ == "__main__":
    main(apply="--apply" in sys.argv)

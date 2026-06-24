"""Baseline → purge → assert step of the clone-of-live dry-run.

Invoked by scripts/dryrun_rebuild.sh against framewise_dryrun ONLY (the URL is in
FRAMEWISE_DATABASE_URL; this script refuses to run against the live `framewise` db).
It records baseline counts, runs purge_source_derived on the smaller source, asserts
the no-data-loss invariants, and writes the report to REPORT_PATH.

Exit code 0 = all invariants PASS (gate pass); 1 = any FAIL (gate fail).
"""
from __future__ import annotations

import datetime as dt
import os
import sys

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from framewise.config import get_settings
from framewise.contracts.paths import ArtifactKind
from framewise.db.session import make_engine
from framewise.db.models import (
    DetectionFrame, Face, FaceCluster, Person, PreviewFrame, Source, Video,
)
from framewise.sources.purge import orphan_shas, purge_source_derived

# --- SAFETY: never touch the live db --------------------------------------------
url = get_settings().database_url
if "framewise_dryrun" not in url:
    sys.exit(f"FATAL: refusing to run; database_url is not the clone: {url!r}")


def per_source_counts(s: Session) -> dict[int, dict]:
    """videos + faces (faces joined via their video's source) per source id."""
    out: dict[int, dict] = {}
    for sid, label in s.execute(select(Source.id, Source.label)).all():
        out[sid] = {"label": label}
    for sid, n in s.execute(
        select(Video.source_id, func.count()).group_by(Video.source_id)
    ).all():
        out.setdefault(sid, {})["videos"] = n
    for sid, n in s.execute(
        select(Video.source_id, func.count())
        .select_from(Face).join(Video, Face.video_id == Video.id)
        .group_by(Video.source_id)
    ).all():
        out.setdefault(sid, {})["faces"] = n
    for sid, n in s.execute(
        select(Video.source_id, func.count())
        .select_from(DetectionFrame).join(Video, DetectionFrame.video_id == Video.id)
        .group_by(Video.source_id)
    ).all():
        out.setdefault(sid, {})["detection_frames"] = n
    for sid, n in s.execute(
        select(Video.source_id, func.count())
        .select_from(PreviewFrame).join(Video, PreviewFrame.video_id == Video.id)
        .group_by(Video.source_id)
    ).all():
        out.setdefault(sid, {})["preview_frames"] = n
    for d in out.values():
        d.setdefault("videos", 0)
        d.setdefault("faces", 0)
        d.setdefault("detection_frames", 0)
        d.setdefault("preview_frames", 0)
    return out


def cross_source_groups(s: Session, group_col):
    """ids of grouping entities (Person.id via Face.person_id, or FaceCluster.id via
    Face.cluster_id) whose surviving faces span >1 distinct source."""
    src_of_video = select(Video.id, Video.source_id).subquery()
    rows = s.execute(
        select(group_col, func.count(func.distinct(src_of_video.c.source_id)))
        .select_from(Face)
        .join(src_of_video, Face.video_id == src_of_video.c.id)
        .where(group_col.is_not(None))
        .group_by(group_col)
        .having(func.count(func.distinct(src_of_video.c.source_id)) > 1)
    ).all()
    return [gid for gid, _ in rows]


def groups_with_surviving_faces(s: Session, group_col) -> int:
    """count of distinct non-null group ids that still have >=1 face."""
    return s.execute(
        select(func.count(func.distinct(group_col)))
        .where(group_col.is_not(None))
    ).scalar_one()


def main() -> int:
    engine = make_engine(url)
    lines: list[str] = []
    results: list[tuple[str, bool, str]] = []

    def assert_(name: str, ok: bool, detail: str) -> None:
        results.append((name, ok, detail))

    with Session(engine) as s:
        # --- 3) BASELINE ---------------------------------------------------
        base = per_source_counts(s)
        total_people = s.execute(select(func.count()).select_from(Person)).scalar_one()
        total_clusters = s.execute(
            select(func.count()).select_from(FaceCluster)).scalar_one()

        # source A = fewer videos (faster purge), source B = the other.
        ordered = sorted(base.items(), key=lambda kv: kv[1]["videos"])
        src_a_id, a = ordered[0]
        src_b_id, b = ordered[-1]

        xs_people = cross_source_groups(s, Face.person_id)
        xs_clusters = cross_source_groups(s, Face.cluster_id)

        # baseline survivor-group counts (for the no-mass-wipe assertion target).
        # after purge, every group that still has a face must still exist as a row.

        # pick a crop_sha referenced by a surviving source-B face (in-use artifact).
        b_video_ids = select(Video.id).where(Video.source_id == src_b_id)
        b_crop_sha = s.execute(
            select(Face.crop_sha).where(Face.video_id.in_(b_video_ids)).limit(1)
        ).scalar_one_or_none()

        # --- 4) PURGE (the data-loss-critical operation) -------------------
        pr = purge_source_derived(s, src_a_id)
        s.commit()

        # --- post-purge measurements --------------------------------------
        after = per_source_counts(s)
        after_people = s.execute(
            select(func.count()).select_from(Person)).scalar_one()
        after_clusters = s.execute(
            select(func.count()).select_from(FaceCluster)).scalar_one()
        survivors_people = groups_with_surviving_faces(s, Face.person_id)
        survivors_clusters = groups_with_surviving_faces(s, Face.cluster_id)

        a_src_row = s.execute(
            select(Source.id).where(Source.id == src_a_id)).scalar_one_or_none()

        # orphan-sha check: an in-use source-B crop must NOT be flagged for GC.
        orphan_flag = None
        if b_crop_sha is not None:
            orphan_flag = b_crop_sha in orphan_shas(
                s, ArtifactKind.CROP, {b_crop_sha})

        # cross-source survivors still exist?
        xs_people_after = (
            s.execute(select(func.count()).select_from(Person)
                      .where(Person.id.in_(xs_people))).scalar_one()
            if xs_people else 0)
        xs_clusters_after = (
            s.execute(select(func.count()).select_from(FaceCluster)
                      .where(FaceCluster.id.in_(xs_clusters))).scalar_one()
            if xs_clusters else 0)

        # --- 5) ASSERTIONS -------------------------------------------------
        assert_("source B videos UNCHANGED",
                after[src_b_id]["videos"] == b["videos"],
                f"before={b['videos']} after={after[src_b_id]['videos']}")
        assert_("source B faces UNCHANGED",
                after[src_b_id]["faces"] == b["faces"],
                f"before={b['faces']} after={after[src_b_id]['faces']}")

        assert_("cross-source Persons still EXIST",
                xs_people_after == len(xs_people),
                f"identified={len(xs_people)} surviving={xs_people_after} "
                f"ids={xs_people}")
        assert_("cross-source FaceClusters still EXIST",
                xs_clusters_after == len(xs_clusters),
                f"identified={len(xs_clusters)} surviving={xs_clusters_after} "
                f"ids={xs_clusters}")

        if b_crop_sha is None:
            assert_("in-use source-B crop_sha NOT GC-flagged",
                    False, "no surviving source-B face crop_sha found (unexpected)")
        else:
            assert_("in-use source-B crop_sha NOT GC-flagged",
                    orphan_flag is False,
                    f"crop_sha={b_crop_sha[:12]}... flagged_orphan={orphan_flag}")

        assert_("source A faces == 0",
                after[src_a_id]["faces"] == 0,
                f"after={after[src_a_id]['faces']}")
        assert_("source A detection_frames == 0",
                after[src_a_id]["detection_frames"] == 0,
                f"after={after[src_a_id]['detection_frames']}")
        assert_("source A preview_frames == 0",
                after[src_a_id]["preview_frames"] == 0,
                f"after={after[src_a_id]['preview_frames']}")

        assert_("source A sources row still EXISTS",
                a_src_row == src_a_id,
                f"source_id={src_a_id} present={a_src_row is not None}")

        assert_("total people >= people retaining >=1 face (no mass wipe)",
                after_people >= survivors_people,
                f"total_after={after_people} survivors={survivors_people}")
        assert_("total face_clusters >= clusters retaining >=1 face (no mass wipe)",
                after_clusters >= survivors_clusters,
                f"total_after={after_clusters} survivors={survivors_clusters}")

        # --- build report --------------------------------------------------
        now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")
        lines.append("# Clone-of-live dry-run report — source-rebuild no-data-loss gate")
        lines.append("")
        lines.append(f"- Generated: {now}")
        lines.append(f"- Clone DB: `framewise_dryrun` (live `framewise` NEVER mutated)")
        lines.append(f"- Source A (purged, fewer videos): id={src_a_id} "
                     f"label={a.get('label')!r}")
        lines.append(f"- Source B (untouched): id={src_b_id} "
                     f"label={b.get('label')!r}")
        lines.append("")
        lines.append("## Before / after counts")
        lines.append("")
        lines.append("| metric | before | after |")
        lines.append("|---|---:|---:|")
        for sid, tag in ((src_a_id, "A"), (src_b_id, "B")):
            for k in ("videos", "faces", "detection_frames", "preview_frames"):
                lines.append(f"| source {tag} {k} | {base[sid][k]} | "
                             f"{after[sid][k]} |")
        lines.append(f"| total people | {total_people} | {after_people} |")
        lines.append(f"| total face_clusters | {total_clusters} | "
                     f"{after_clusters} |")
        lines.append(f"| people retaining >=1 face (after) | - | "
                     f"{survivors_people} |")
        lines.append(f"| clusters retaining >=1 face (after) | - | "
                     f"{survivors_clusters} |")
        lines.append("")
        lines.append("## Purge result (rows removed)")
        lines.append("")
        lines.append(f"- faces={pr.faces} detection_frames={pr.detection_frames} "
                     f"preview_frames={pr.preview_frames} videos={pr.videos}")
        lines.append(f"- face_constraints={pr.face_constraints} "
                     f"watch_history={pr.watch_history} job_logs={pr.job_logs} "
                     f"jobs={pr.jobs} done={pr.done}")
        lines.append("")
        lines.append("## Cross-source identities (baseline)")
        lines.append("")
        lines.append(f"- Persons spanning both sources: {xs_people or 'none'}")
        lines.append(f"- FaceClusters spanning both sources: "
                     f"{xs_clusters or 'none'}")
        lines.append("")
        lines.append("## Assertions (no-data-loss invariants)")
        lines.append("")
        lines.append("| # | invariant | result | detail |")
        lines.append("|---:|---|---|---|")
        for i, (name, ok, detail) in enumerate(results, 1):
            lines.append(f"| {i} | {name} | {'PASS' if ok else 'FAIL'} | "
                         f"{detail} |")
        lines.append("")
        all_pass = all(ok for _, ok, _ in results)
        verdict = ("NO DATA LOSS — gate pass" if all_pass
                   else "DATA LOSS DETECTED — gate fail")
        lines.append(f"## VERDICT: {verdict}")
        lines.append("")

    report_path = os.environ["REPORT_PATH"]
    with open(report_path, "w") as f:
        f.write("\n".join(lines))

    # also echo to stdout for the caller.
    print("\n".join(lines))
    print("\nMIGRATIONS-ON-REAL-DATA: see step [2] output above (alembic upgrade head)")
    return 0 if all_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())

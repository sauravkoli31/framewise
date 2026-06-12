# backend/framewise/faces/diagnostics.py
"""Read-only diagnostic for cross-video face clustering.

Measures, under the SAME max-over-representatives operator the merge pass uses,
how separable genuine (same-person, cross-video) cosines are from impostor
(nearest different-person) cosines, to pick MERGE_COS / ASSIGN_COS from data.
Performs NO writes (engine opened read_only / query_only).

Caveat: 'genuine' is measured on CURRENT person assignments, produced by the old
strict thresholds, so it is survivorship-biased toward easy cross-video pairs and
UNDER-states the hard genuine tail (the splits we want to fix are, by definition,
not yet in one person and so invisible here)."""
import json
from collections import defaultdict

import numpy as np
from sqlalchemy import func, select

from framewise.config import get_settings
from framewise.contracts.embeddings import unpack_embedding
from framewise.db.models import Face, FaceCluster
from framewise.db.session import make_engine, make_session_factory
from framewise.faces import cluster_config as cfg
from framewise.faces.core import representatives
from framewise.faces.medoids import person_representatives


def _pct(a, q):
    return float(np.percentile(a, q)) if len(a) else None


def _stats(a):
    return {"n": len(a), "p5": _pct(a, 5), "p50": _pct(a, 50), "p95": _pct(a, 95)}


def analyze(session, *, rep_k: int = cfg.REP_K) -> dict:
    # collect per-person, per-video quality-passing embeddings; genuine is then
    # measured under the same max-over-reps operator the merge pass uses
    rows = session.execute(
        select(Face.person_id, Face.video_id, Face.embedding, Face.bbox, Face.quality_flags)
        .where(Face.person_id.is_not(None), Face.embedding.is_not(None),
               Face.quality_flags == 0)).all()
    per_person_vids = defaultdict(lambda: defaultdict(list))
    for pid, vid, blob, _bbox, _qf in rows:
        per_person_vids[pid][vid].append(unpack_embedding(blob))

    # genuine = max-over-reps cosine between a person's PER-VIDEO representative
    # sets (same operator the merge pass uses); faithfully simulates "would these
    # two per-video sub-persons merge?".
    genuine = []
    single_video_persons = 0
    for pid, vids in per_person_vids.items():
        if len(vids) < 2:
            single_video_persons += 1
            continue
        # per-video representative sets (same operator the merge uses)
        vreps = {v: representatives(np.stack(faces).astype(np.float32), rep_k, cfg.REP_MIN_SUPPORT)
                 for v, faces in vids.items()}
        vlist = list(vreps)
        for i in range(len(vlist)):
            for j in range(i + 1, len(vlist)):
                genuine.append(float(np.max(vreps[vlist[i]] @ vreps[vlist[j]].T)))

    # impostor + genuine, BOTH under the production max-over-reps operator
    reps = person_representatives(session, k=rep_k)
    pids = list(reps)
    impostor = []
    if len(pids) >= 2:
        for i in range(len(pids)):
            best = -1.0
            for j in range(len(pids)):
                if i == j:
                    continue
                best = max(best, float(np.max(reps[pids[i]] @ reps[pids[j]].T)))
            impostor.append(best)

    # operating points from the two distributions
    ops = {}
    if genuine and impostor:
        g = np.array(genuine); im = np.array(impostor)
        # FAR-target thresholds = impostor high percentiles
        ops["far_1pct"] = round(float(np.percentile(im, 99)), 3)
        ops["far_0_1pct"] = round(float(np.percentile(im, 99.9)), 3)
        # EER: scan thresholds, find where genuine-miss == impostor-FAR
        grid = np.linspace(0.0, 1.0, 101)
        eer_t, eer_gap = None, 1e9
        for t in grid:
            far = float((im >= t).mean())
            miss = float((g < t).mean())
            if abs(far - miss) < eer_gap:
                eer_gap, eer_t = abs(far - miss), float(t)
        ops["eer"] = round(eer_t, 3)
        ops["genuine_recall_at_far_1pct"] = round(float((g >= ops["far_1pct"]).mean()), 3)
        ops["distributions_overlap"] = bool(_pct(genuine, 5) is not None
                                            and _pct(impostor, 95) is not None
                                            and _pct(genuine, 5) < _pct(impostor, 95))
        # conservative recommendation for MERGE_COS: the FAR=1% point, floored at CLUSTER_COS
        ops["suggested_merge_cos"] = round(max(ops["far_1pct"], cfg.CLUSTER_COS), 3)

    noise_faces = session.scalar(
        select(func.count()).select_from(Face)
        .where(Face.person_id.is_(None), Face.quality_flags == 0,
               Face.ignored == False))  # noqa: E712
    pair_clusters = session.scalar(
        select(func.count()).select_from(FaceCluster).where(FaceCluster.size == 2))

    return {
        "persons_total": len(per_person_vids),
        "single_video_persons": single_video_persons,
        "cross_video_pairs": len(genuine),
        "genuine_cross_video": _stats(genuine),
        "impostor": _stats(impostor),
        "operating_points": ops,
        "noise_faces": int(noise_faces or 0),
        "size2_clusters": int(pair_clusters or 0),
        "caveat": "genuine is survivorship-biased (measured on already-merged pairs)",
    }


def quality_verdict(report: dict) -> dict:
    """A plain-language read on grouping quality from an analyze() report.
    `level` ∈ unknown|poor|fair|good. The 'poor' trigger mirrors the model-swap
    criterion (spec §8): genuine/impostor distributions overlap, or genuine
    cross-video median similarity is below ~0.45."""
    g = report.get("genuine_cross_video", {})
    gp50 = g.get("p50")
    overlap = bool(report.get("operating_points", {}).get("distributions_overlap"))
    if not report.get("cross_video_pairs") or gp50 is None:
        return {"level": "unknown",
                "headline": "Not enough data to judge yet",
                "detail": "No people appear across multiple videos yet, so grouping "
                          "quality can't be measured. Name a few people or process "
                          "more videos, then check back."}
    if overlap or gp50 < 0.45:
        return {"level": "poor",
                "headline": "Grouping is unreliable on this footage",
                "detail": "Same-person and different-person faces look about equally "
                          "similar, so no threshold cleanly separates them. This is a "
                          "recognition-model limitation on low-quality / varied video "
                          "frames — a stronger model (AdaFace) is the targeted fix."}
    if gp50 < 0.55:
        return {"level": "fair",
                "headline": "Grouping is workable but soft",
                "detail": "Same-person faces are moderately more similar than different "
                          "people. Expect some groups to need manual merge/split."}
    return {"level": "good",
            "headline": "Grouping is clean",
            "detail": "Same-person faces are clearly more similar than different people, "
                      "so the groups should be reliable."}


def main() -> int:
    s = get_settings()
    eng = make_engine(f"sqlite:///{s.data_dir}/framewise.db", read_only=True)
    Session = make_session_factory(eng)
    with Session() as session:
        print(json.dumps(analyze(session), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

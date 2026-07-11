"""Pure face-identity algorithms: arrays in, labels/groups/arrays out.

THE SEAM: this module must stay runnable with no database — no SQLAlchemy and
no DB-model imports (guarded by test_core_module_stays_pure, which greps this
source — keep those module names out of comments here too). The backend
wraps these functions with DB orchestration (cluster.py, medoids.py, merge.py);
benchmarks/ feeds them labeled embedding matrices directly. All embedding rows
are L2-normalized float32, so cosine == dot."""
from collections.abc import Set as AbstractSet
import numpy as np
from sklearn.cluster import KMeans

from framewise.contracts.embeddings import l2_normalize


def greedy_threshold_labels(mat: np.ndarray, threshold: float, min_cluster_size: int) -> list[int]:
    """Greedy single-pass grouping: each row joins the existing group whose
    running centroid it is most similar to, if that cosine >= threshold; else it
    seeds a new group. Membership is against the aggregate centroid (NOT any
    single member), so it does not chain distinct identities the way single-
    linkage does. Groups smaller than min_cluster_size become noise (-1).
    Returns a label per row (contiguous 0..K-1 for kept groups, -1 for noise)."""
    members: list[list[int]] = []
    sums: list[np.ndarray] = []
    norms: list[float] = []   # ||sums[g]||, cached; only changes on append
    for i in range(len(mat)):
        vec = mat[i]
        best, best_sim = -1, threshold
        for g in range(len(sums)):
            # a group's centroid (running SUM) only changes when a member is
            # appended, so its norm is cached instead of recomputed per compare.
            sim = float(vec @ sums[g]) / (norms[g] or 1.0)
            if sim >= best_sim:
                best, best_sim = g, sim
        if best == -1:
            sums.append(vec.copy())
            members.append([i])
            norms.append(float(np.linalg.norm(sums[-1])))
        else:
            sums[best] = sums[best] + vec
            members[best].append(i)
            norms[best] = float(np.linalg.norm(sums[best]))
    # keep only groups >= min_cluster_size, renumber contiguously, rest -> -1
    labels = [-1] * len(mat)
    nxt = 0
    for g, mem in enumerate(members):
        if len(mem) >= min_cluster_size:
            for idx in mem:
                labels[idx] = nxt
            nxt += 1
    return labels


def two_stage_labels(mat: np.ndarray, video_ids: list[int], *, intra_threshold: float,
                     cross_threshold: float, min_cluster_size: int) -> list[int]:
    """Two-stage face clustering. Stage 1: within each video, group rows with
    greedy_threshold_labels(intra_threshold, min_cluster_size=1) -> per-video
    'units'; each unit's embedding is the L2-normalized MEAN of its members
    (averaging reduces per-frame noise). Stage 2: greedy_threshold_labels over
    the UNIT centroids at cross_threshold -> unit->cluster; expand back to a
    per-row label. A final cluster is kept iff its TOTAL member-row count >=
    min_cluster_size, else its rows become noise (-1). Labels are contiguous
    0..K-1 for kept clusters, -1 for noise. Deterministic for a fixed input
    order (process videos in first-appearance order; rows keep their order)."""
    n = len(mat)
    if n == 0:
        return []

    # --- Stage 1: partition by video, run greedy within each video -----------
    # Preserve first-appearance order of video ids.
    seen_vids: list[int] = []
    vid_to_rows: dict[int, list[int]] = {}
    for row_idx, vid in enumerate(video_ids):
        if vid not in vid_to_rows:
            seen_vids.append(vid)
            vid_to_rows[vid] = []
        vid_to_rows[vid].append(row_idx)

    # unit_id -> list of row indices
    unit_rows: list[list[int]] = []
    # for each row, its unit id
    row_to_unit: list[int] = [-1] * n

    for vid in seen_vids:
        rows = vid_to_rows[vid]
        submat = mat[rows]
        intra_labels = greedy_threshold_labels(submat, intra_threshold, min_cluster_size=1)
        # Group by intra label -> unit
        intra_to_unit: dict[int, int] = {}
        for local_i, lbl in enumerate(intra_labels):
            if lbl not in intra_to_unit:
                intra_to_unit[lbl] = len(unit_rows)
                unit_rows.append([])
            uid = intra_to_unit[lbl]
            global_row = rows[local_i]
            unit_rows[uid].append(global_row)
            row_to_unit[global_row] = uid

    # --- Stage 2: build unit centroids, cluster them cross-video --------------
    n_units = len(unit_rows)
    unit_mat = np.empty((n_units, mat.shape[1]), dtype=np.float32)
    for uid, row_idxs in enumerate(unit_rows):
        centroid = mat[row_idxs].mean(axis=0)
        unit_mat[uid] = l2_normalize(centroid)

    cross_labels = greedy_threshold_labels(unit_mat, cross_threshold, min_cluster_size=1)

    # Map each row -> cross-cluster label of its unit
    row_cross: list[int] = [cross_labels[row_to_unit[i]] for i in range(n)]

    # --- Final min-size filter ------------------------------------------------
    # Count total member rows per cross-cluster
    from collections import Counter
    cross_counts: Counter[int] = Counter(row_cross)
    kept: dict[int, int] = {}
    nxt = 0
    for clabel, count in sorted(cross_counts.items()):
        if clabel == -1:
            continue
        if count >= min_cluster_size:
            kept[clabel] = nxt
            nxt += 1

    labels = [-1] * n
    for i in range(n):
        cl = row_cross[i]
        if cl != -1 and cl in kept:
            labels[i] = kept[cl]
    return labels


def enforce_cannot_link(labels: list[int], cannot_pairs: list[tuple[int, int]]) -> list[int]:
    """If two rows in the same non-noise group are CANNOT-linked, move the
    second to a fresh label so they land in different groups. Pairs are ROW
    INDICES into the matrix that produced `labels` (callers map their own ids
    to row indices). Returns a new list; the input is not mutated. Indices must
    be valid rows; split faces become singleton groups (intentionally exempt
    from min_cluster_size)."""
    out = list(labels)
    next_label = max(out) + 1 if out else 0
    for ia, ib in cannot_pairs:
        if out[ia] != -1 and out[ia] == out[ib]:
            out[ib] = next_label   # split b out into its own cluster
            next_label += 1
    return out


def representatives(mat: np.ndarray, k: int, min_support: int) -> np.ndarray:
    """Up to k mode-representative unit vectors via KMeans-medoid. Each KMeans
    mode with >= min_support members contributes its MEDOID (member nearest the
    mode mean). Modes below support are dropped as likely noise. Returns real
    face embeddings (not synthetic centroids); deterministic (random_state=0)."""
    n = len(mat)
    if n <= k:
        return mat.copy()
    k_eff = min(k, int(np.unique(mat, axis=0).shape[0]))
    if k_eff < 2:
        center = l2_normalize(mat.mean(axis=0))
        return mat[int(np.argmax(mat @ center))].reshape(1, -1).copy()
    labels = KMeans(n_clusters=k_eff, random_state=0, n_init=10).fit(mat).labels_
    reps = []
    for c in range(k_eff):
        members = mat[labels == c]
        if len(members) < min_support:
            continue
        center = l2_normalize(members.mean(axis=0))
        reps.append(members[int(np.argmax(members @ center))])
    if not reps:                                  # all modes below support
        center = l2_normalize(mat.mean(axis=0))
        reps.append(mat[int(np.argmax(mat @ center))])
    return np.stack(reps).astype(np.float32)


def complete_linkage_groups(sims: np.ndarray, threshold: float,
                            confirmed: frozenset[int] = frozenset(),
                            blocked: AbstractSet[frozenset] = frozenset()) -> list[list[int]]:
    """Greedy best-pair-first COMPLETE-LINKAGE grouping over an (n, n) symmetric
    similarity matrix of indices 0..n-1. Two groups merge only if EVERY cross
    pair is >= threshold (no single-linkage chaining), the union contains <= 1
    `confirmed` index, and no cross pair is in `blocked` (set of 2-index
    frozensets). Returns groups of size >= 2 as sorted index lists, in index
    order of their smallest member. The diagonal is never read. Tie-breaking
    is deterministic: equal-similarity pairs are processed in ascending (i, j)
    order, which can affect grouping on exact ties."""
    n = len(sims)
    pairs = []
    for i in range(n):
        for j in range(i + 1, n):
            if i in confirmed and j in confirmed:
                continue
            if frozenset((i, j)) in blocked:
                continue
            if sims[i, j] >= threshold:
                pairs.append((float(sims[i, j]), i, j))
    pairs.sort(key=lambda t: (-t[0], t[1], t[2]))

    member_set: dict[int, set] = {i: {i} for i in range(n)}     # shared set per group

    def can_merge(ga: set, gb: set) -> bool:
        if sum(1 for p in (ga | gb) if p in confirmed) > 1:
            return False
        for x in ga:
            for y in gb:
                if frozenset((x, y)) in blocked:
                    return False
                if sims[x, y] < threshold:     # COMPLETE-linkage clique
                    return False
        return True

    for _sim, a, b in pairs:
        ga, gb = member_set[a], member_set[b]
        if ga is gb or not can_merge(ga, gb):
            continue
        merged = ga | gb
        for p in merged:
            member_set[p] = merged

    seen, groups = set(), []
    for i in range(n):
        key = frozenset(member_set[i])
        if key in seen or len(key) < 2:
            continue
        seen.add(key)
        groups.append(sorted(key))
    return groups


def rank_person_matches(centroid: np.ndarray, rep_mat: np.ndarray, owner: np.ndarray,
                        n_persons: int, top_k: int, floor: float) -> list[tuple[int, float]]:
    """Rank persons by how well a cluster centroid matches their representatives.

    centroid: unit (DIM). rep_mat: (sum_k, DIM) L2-normalized person reps stacked.
    owner: (sum_k,) maps each rep row to a person index in [0, n_persons). Returns
    up to top_k (person_index, score) pairs where score = max-over-that-person's-
    reps cosine and score >= floor, sorted by score desc (ties broken by lower
    person index). All rows are unit vectors, so cosine == dot."""
    if rep_mat.size == 0 or n_persons == 0:
        return []
    sims = rep_mat @ centroid                      # (sum_k,)
    scored: list[tuple[int, float]] = []
    for i in range(n_persons):
        member = sims[owner == i]
        if member.size:
            s = float(member.max())
            if s >= floor:
                scored.append((i, s))
    scored.sort(key=lambda t: (-t[1], t[0]))
    return scored[:top_k]

import os
"""Library-wide, set-based orphan-sha computation (§P1.3, Task 6).

`orphan_shas(session, kind, candidate_shas)` returns the subset of candidates
referenced by NO surviving row, unioning ALL holder tables for that kind. The
"surviving" check is library-wide (every row in every holder), NOT scoped to one
source — a content-addressed sha shared by another source's surviving Face (or by a
surviving PersonReference) must NEVER be returned as orphan (the data-loss guard).

Also pins the cost contract: the number of SQL queries is O(holders), invariant
under candidate count (one query per holder, not one per sha).

PORT NOTE (reconciled to current master schema): master has a PersonReference model
+ the ArtifactKind.REFERENCE kind, so CROP has TWO holders (faces.crop_sha OR
person_references.crop_sha) and REFERENCE has one (person_references.image_sha).
The holder-map test below asserts master's reality (not the source branch's, where
CROP had a single faces.crop_sha holder). Two added tests cover the end-to-end
data-safety guarantees the brief mandates: a person/cluster whose faces span TWO
sources survives purging one source, and a crop sha still referenced by a surviving
row (a surviving Face of another source, or a surviving PersonReference) is NOT an
orphan after that purge.
"""
from sqlalchemy import event, func, select

from framewise.contracts.paths import ArtifactKind
from framewise.db.models import (
    Base, DetectionFrame, Face, FaceCluster, Person, PersonReference, PreviewFrame,
    Source, Video,
)
from framewise.db.session import make_engine, make_session_factory
from framewise.sources.purge import HOLDERS, orphan_shas, purge_source_derived


def _session(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    return make_session_factory(eng)


def _sha(c: str) -> str:
    return c * 64  # 64-char lowercase hex (single hex digit repeated)


def _count(s, model, **w) -> int:
    q = select(func.count()).select_from(model)
    for k, v in w.items():
        q = q.where(getattr(model, k) == v)
    return s.scalar(q)


def _seed_two_sources(s):
    """Source A + Source B. A shared crop sha used by a Face in BOTH; an exclusive
    crop sha used only by an A Face; a frame/preview/thumb/hero per source."""
    a = Source(label="A", root_path="/a")
    b = Source(label="B", root_path="/b")
    s.add_all([a, b]); s.flush()
    va = Video(source_id=a.id, abs_path="/a/v", content_hash="ha", filename="a.mp4",
               thumbnail_sha=_sha("a"))
    vb = Video(source_id=b.id, abs_path="/b/v", content_hash="hb", filename="b.mp4",
               thumbnail_sha=_sha("b"))
    s.add_all([va, vb]); s.flush()
    fra = DetectionFrame(video_id=va.id, ts_seconds=1, image_sha=_sha("d"))
    frb = DetectionFrame(video_id=vb.id, ts_seconds=1, image_sha=_sha("e"))
    s.add_all([fra, frb]); s.flush()
    cl = FaceCluster(size=2, status="unreviewed", version=1, hero_sha=_sha("9"))
    s.add(cl); s.flush()
    s.add(PreviewFrame(video_id=va.id, ts_seconds=2, image_sha=_sha("7")))
    shared, excl = _sha("c"), _sha("f")
    s.add(Face(video_id=va.id, frame_id=fra.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
               crop_sha=shared, quality_flags=0, aligned=True, cluster_id=cl.id))
    s.add(Face(video_id=va.id, frame_id=fra.id, det_index=1, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
               crop_sha=excl, quality_flags=0, aligned=True, cluster_id=cl.id))
    s.add(Face(video_id=vb.id, frame_id=frb.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
               crop_sha=shared, quality_flags=0, aligned=True, cluster_id=cl.id))
    s.commit()
    return {"shared": shared, "excl": excl}


def test_shared_crop_sha_is_not_orphaned(tmp_path):
    """A crop sha referenced by a surviving Face of ANOTHER source must NOT be
    returned as orphan — the cross-source data-loss guard."""
    Session = _session(tmp_path)
    with Session() as s:
        ids = _seed_two_sources(s)
        # imagine source A's faces with the shared sha were just deleted, but B's
        # Face with the same sha survives -> still referenced -> not orphan.
        out = orphan_shas(s, ArtifactKind.CROP, {ids["shared"]})
        assert out == set(), f"shared crop sha must not be orphaned, got {out}"


def test_unreferenced_crop_sha_is_orphaned(tmp_path):
    """A candidate sha referenced by no surviving row is orphaned."""
    Session = _session(tmp_path)
    with Session() as s:
        _seed_two_sources(s)
        gone = _sha("0")  # never inserted
        out = orphan_shas(s, ArtifactKind.CROP, {gone})
        assert out == {gone}


def test_mixed_candidates_partition_correctly(tmp_path):
    """Mix of referenced + unreferenced candidates: only the unreferenced come back."""
    Session = _session(tmp_path)
    with Session() as s:
        ids = _seed_two_sources(s)
        gone = _sha("0")
        # `excl` is still referenced by a surviving A Face here (nothing deleted),
        # so it is NOT orphan. Only the never-inserted `gone` is.
        out = orphan_shas(s, ArtifactKind.CROP, {ids["shared"], ids["excl"], gone})
        assert out == {gone}


def test_other_kinds_use_their_holders(tmp_path):
    """Each kind probes its own holder table(s)."""
    Session = _session(tmp_path)
    with Session() as s:
        _seed_two_sources(s)
        assert orphan_shas(s, ArtifactKind.THUMB, {_sha("a")}) == set()       # video thumb
        assert orphan_shas(s, ArtifactKind.THUMB, {_sha("0")}) == {_sha("0")}
        assert orphan_shas(s, ArtifactKind.DETECTION, {_sha("d")}) == set()   # det frame
        assert orphan_shas(s, ArtifactKind.PREVIEW, {_sha("7")}) == set()     # preview frame
        assert orphan_shas(s, ArtifactKind.HERO, {_sha("9")}) == set()        # cluster hero
        assert orphan_shas(s, ArtifactKind.HERO, {_sha("0")}) == {_sha("0")}


def test_empty_candidates_runs_no_query(tmp_path):
    """Empty candidate set is a trivial empty result (no DB round-trip needed)."""
    Session = _session(tmp_path)
    with Session() as s:
        _seed_two_sources(s)
        assert orphan_shas(s, ArtifactKind.CROP, set()) == set()


def test_holders_map_covers_all_kinds():
    """Every ArtifactKind on master has at least one holder; CROP holders on master
    are exactly {faces.crop_sha, person_references.crop_sha} (the PersonReference
    workflow adds a second CROP holder), and REFERENCE is held by
    person_references.image_sha."""
    for kind in ArtifactKind:
        assert HOLDERS.get(kind), f"no holders mapped for {kind}"
    crop_tables = {col.table.name for col in HOLDERS[ArtifactKind.CROP]}
    assert crop_tables == {"faces", "person_references"}, (
        f"CROP holders on master: {crop_tables}")
    ref_tables = {col.table.name for col in HOLDERS[ArtifactKind.REFERENCE]}
    assert ref_tables == {"person_references"}, (
        f"REFERENCE holders on master: {ref_tables}")


def test_reference_crop_sha_keeps_crop_alive(tmp_path):
    """A crop sha held ONLY by a surviving PersonReference (no Face references it)
    must NOT be orphaned — PersonReference.crop_sha is a CROP holder on master, so a
    Face deletion that leaves the reference intact keeps the crop alive."""
    Session = _session(tmp_path)
    with Session() as s:
        p = Person(name="P"); s.add(p); s.flush()
        ref_crop = _sha("3")
        ref_img = _sha("4")
        s.add(PersonReference(person_id=p.id, status="ready",
                              crop_sha=ref_crop, image_sha=ref_img))
        s.commit()
        # No Face references ref_crop, but a surviving PersonReference does ->
        # not orphan. The REFERENCE image sha is likewise held.
        assert orphan_shas(s, ArtifactKind.CROP, {ref_crop}) == set()
        assert orphan_shas(s, ArtifactKind.REFERENCE, {ref_img}) == set()
        # An unreferenced reference image IS orphan.
        assert orphan_shas(s, ArtifactKind.REFERENCE, {_sha("0")}) == {_sha("0")}


def test_query_count_is_o_holders_not_o_candidates(tmp_path):
    """The query count is invariant under candidate count: one query per holder,
    NOT one per sha. Assert the count is equal for 10 vs 500 candidates."""
    Session = _session(tmp_path)
    with Session() as s:
        _seed_two_sources(s)
        eng = s.get_bind()

        def _count_for(n):
            counter = {"n": 0}

            def _before(conn, cursor, statement, params, context, executemany):
                counter["n"] += 1

            event.listen(eng, "before_cursor_execute", _before)
            try:
                # 64-char hex strings, all distinct, none referenced
                cands = {format(i, "064x") for i in range(n)}
                orphan_shas(s, ArtifactKind.CROP, cands)
            finally:
                event.remove(eng, "before_cursor_execute", _before)
            return counter["n"]

        small = _count_for(10)
        large = _count_for(500)
        assert small == large, (
            f"query count must be O(holders), invariant under candidate count; "
            f"got {small} for 10 candidates, {large} for 500"
        )
        # CROP has exactly two holders on master (faces + person_references). None of
        # the candidates are referenced, so neither holder short-circuits -> two
        # queries, invariant under candidate count.
        assert small == 2, f"expected one query per CROP holder (2), got {small}"


# --- end-to-end cross-source data-safety guarantees (brief Step 3) -----------

def test_cross_source_person_and_cluster_survive_purging_one_source(tmp_path):
    """DATA-LOSS GUARD (end-to-end): a Person and a FaceCluster whose faces span TWO
    sources must SURVIVE purging only ONE of them. purge_source_derived deletes only
    the purged source's faces; the other source's faces (and thus the person/cluster
    rows they reference) remain. The shared crop sha those faces use must NOT become
    an orphan, because a surviving Face still references it."""
    Session = _session(tmp_path)
    with Session() as s:
        person = Person(name="shared person")
        s.add(person); s.flush()
        a = Source(label="A", root_path="/a")
        b = Source(label="B", root_path="/b")
        s.add_all([a, b]); s.flush()
        va = Video(source_id=a.id, abs_path="/a/v", content_hash="ha",
                   filename="a.mp4", thumbnail_sha=_sha("a"))
        vb = Video(source_id=b.id, abs_path="/b/v", content_hash="hb",
                   filename="b.mp4", thumbnail_sha=_sha("b"))
        s.add_all([va, vb]); s.flush()
        fra = DetectionFrame(video_id=va.id, ts_seconds=1, image_sha=_sha("d"))
        frb = DetectionFrame(video_id=vb.id, ts_seconds=1, image_sha=_sha("e"))
        s.add_all([fra, frb]); s.flush()
        # one cluster + one person, each spanning BOTH sources' faces
        cl = FaceCluster(person_id=person.id, size=2, status="unreviewed",
                         version=1, hero_sha=_sha("9"))
        s.add(cl); s.flush()
        shared_crop = _sha("c")
        s.add(Face(video_id=va.id, frame_id=fra.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0],
                   det_score=0.9, crop_sha=shared_crop, quality_flags=0,
                   aligned=True, cluster_id=cl.id, person_id=person.id))
        s.add(Face(video_id=vb.id, frame_id=frb.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0],
                   det_score=0.9, crop_sha=shared_crop, quality_flags=0,
                   aligned=True, cluster_id=cl.id, person_id=person.id))
        s.commit()

        # purge ONLY source A
        result = purge_source_derived(s, a.id, chunk_size=1)
        assert result.done

        # A's video/face are gone; B's survive.
        assert _count(s, Video, source_id=a.id) == 0
        assert _count(s, Video, source_id=b.id) == 1
        assert _count(s, Face, video_id=va.id) == 0
        assert _count(s, Face, video_id=vb.id) == 1
        # The cross-source Person and FaceCluster were NOT deleted by the derived
        # purge (they span sources; purge_source_derived only touches video-scoped
        # rows). They survive for B's faces to keep referencing.
        assert s.get(Person, person.id) is not None, "cross-source person deleted!"
        assert s.get(FaceCluster, cl.id) is not None, "cross-source cluster deleted!"
        # And the shared crop sha is STILL referenced by B's surviving Face -> NOT an
        # orphan. This is the artifact-level data-loss guard.
        assert orphan_shas(s, ArtifactKind.CROP, {shared_crop}) == set(), (
            "shared crop sha orphaned despite a surviving Face referencing it")
        # The cluster hero sha is likewise still alive (cluster survives).
        assert orphan_shas(s, ArtifactKind.HERO, {_sha("9")}) == set()


def test_sha_referenced_by_surviving_row_not_in_orphan_set_after_purge(tmp_path):
    """After purging source A, a crop sha A used EXCLUSIVELY is an orphan, but one
    SHARED with a surviving B Face is NOT — proving orphan computation never returns
    a sha a surviving row still references."""
    Session = _session(tmp_path)
    with Session() as s:
        ids = _seed_two_sources(s)
        a_id = s.scalar(select(Source.id).where(Source.label == "A"))
        # collect A's crop shas BEFORE purge (what GC would consider candidates)
        va_id = s.scalar(select(Video.id).where(Video.source_id == a_id))
        a_crops = {c for (c,) in s.execute(
            select(Face.crop_sha).where(Face.video_id == va_id)).all()}
        assert ids["shared"] in a_crops and ids["excl"] in a_crops

        purge_source_derived(s, a_id, chunk_size=5000)

        # GC asks: of A's old crop shas, which are now orphan library-wide?
        orphans = orphan_shas(s, ArtifactKind.CROP, a_crops)
        # `excl` was used only by A -> now orphan. `shared` is still on a B Face ->
        # NOT orphan (the surviving-row guard).
        assert ids["excl"] in orphans, "exclusive A crop should be orphan after purge"
        assert ids["shared"] not in orphans, (
            "shared crop is still referenced by a surviving B Face — must NOT orphan")

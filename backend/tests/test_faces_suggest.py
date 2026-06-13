import numpy as np
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import (Base, Source, Video, DetectionFrame, Face,
                                 FaceCluster, Person)
from framewise.contracts.embeddings import pack_embedding, l2_normalize
from framewise.faces.suggest import cluster_suggestions, _confidence


def _setup(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path/'db.sqlite'}"); Base.metadata.create_all(eng)
    return make_session_factory(eng)


def _face(s, v, fr, idx, emb, person_id=None, cluster_id=None, locked=False, flags=0):
    f = Face(video_id=v, frame_id=fr, det_index=idx, bbox="[]", det_score=0.9,
             crop_sha=f"{idx:064d}", embedding=pack_embedding(emb), quality_flags=flags,
             aligned=True, person_id=person_id, cluster_id=cluster_id, locked=locked)
    s.add(f); s.flush(); return f


def _scaffold(s):
    src = Source(label="s", root_path="/x"); s.add(src); s.flush()
    v = Video(source_id=src.id, abs_path="/x/a", content_hash="h", filename="a"); s.add(v); s.flush()
    fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
    return v, fr


def test_confidence_bands():
    from framewise.faces import cluster_config as cfg
    assert _confidence(cfg.ASSIGN_COS) == "strong"
    assert _confidence(cfg.SUGGEST_LIKELY_COS) == "likely"
    assert _confidence(cfg.SUGGEST_LIKELY_COS - 0.001) == "possible"


def test_suggests_confirmed_person_and_skips_provisional(tmp_path):
    Session = _setup(tmp_path)
    with Session() as s:
        v, fr = _scaffold(s)
        momv = l2_normalize(np.array([1.0] + [0.0]*511, dtype=np.float32))
        otherv = l2_normalize(np.array([0.0, 1.0] + [0.0]*510, dtype=np.float32))
        # Confirmed person "Mom" (locked faces)
        mom = Person(name="Mom"); s.add(mom); s.flush()
        for i in range(3):
            _face(s, v.id, fr.id, i, momv, person_id=mom.id, locked=True)
        # Provisional person (NO locked faces) near `otherv` — must NOT be suggested
        prov = Person(name="Person 2"); s.add(prov); s.flush()
        for i in range(3, 6):
            _face(s, v.id, fr.id, i, otherv, person_id=prov.id, locked=False)
        # Unreviewed cluster whose centroid == momv
        c = FaceCluster(size=2, status="unreviewed", version=1,
                        centroid=pack_embedding(momv)); s.add(c); s.flush()
        s.commit()
        out = cluster_suggestions(s, [c.id])
        assert [g["person_id"] for g in out[c.id]] == [mom.id]
        assert out[c.id][0]["name"] == "Mom"
        assert out[c.id][0]["confidence"] == "strong"
        assert prov.id not in [g["person_id"] for g in out[c.id]]


def test_no_confirmed_people_yields_empty(tmp_path):
    Session = _setup(tmp_path)
    with Session() as s:
        v, fr = _scaffold(s)
        momv = l2_normalize(np.array([1.0] + [0.0]*511, dtype=np.float32))
        c = FaceCluster(size=2, status="unreviewed", version=1,
                        centroid=pack_embedding(momv)); s.add(c); s.flush()
        s.commit()
        assert cluster_suggestions(s, [c.id]) == {c.id: []}


def test_missing_centroid_falls_back_to_faces(tmp_path):
    Session = _setup(tmp_path)
    with Session() as s:
        v, fr = _scaffold(s)
        momv = l2_normalize(np.array([1.0] + [0.0]*511, dtype=np.float32))
        mom = Person(name="Mom"); s.add(mom); s.flush()
        for i in range(3):
            _face(s, v.id, fr.id, i, momv, person_id=mom.id, locked=True)
        # cluster with NO centroid but member faces near momv
        c = FaceCluster(size=2, status="unreviewed", version=1, centroid=None); s.add(c); s.flush()
        for i in range(3, 5):
            _face(s, v.id, fr.id, i, momv, cluster_id=c.id)
        s.commit()
        out = cluster_suggestions(s, [c.id])
        assert out[c.id] and out[c.id][0]["person_id"] == mom.id


def test_empty_cluster_ids_returns_empty(tmp_path):
    Session = _setup(tmp_path)
    with Session() as s:
        assert cluster_suggestions(s, []) == {}


def test_ranks_multiple_confirmed_people_by_score_and_caps_top_k(tmp_path):
    Session = _setup(tmp_path)
    with Session() as s:
        v, fr = _scaffold(s)

        def axis(i):
            e = np.zeros(512, dtype=np.float32); e[i] = 1.0
            return l2_normalize(e)

        people = []
        for pi in range(3):
            p = Person(name=f"P{pi}"); s.add(p); s.flush()
            for j in range(3):
                _face(s, v.id, fr.id, pi * 10 + j, axis(pi), person_id=p.id, locked=True)
            people.append(p)
        # centroid mostly along axis0, partly axis1, nothing on axis2
        blend = l2_normalize(axis(0) * 0.9 + axis(1) * 0.4)
        c = FaceCluster(size=2, status="unreviewed", version=1,
                        centroid=pack_embedding(blend)); s.add(c); s.flush()
        s.commit()
        out = cluster_suggestions(s, [c.id], top_k=2)
        result = out[c.id]
        assert result[0]["person_id"] == people[0].id          # closest first
        assert len(result) <= 2                                  # top_k respected
        assert people[2].id not in [g["person_id"] for g in result]  # below floor, excluded
        scores = [g["score"] for g in result]
        assert scores == sorted(scores, reverse=True)            # descending

import os
import numpy as np
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import (Base, Source, Video, DetectionFrame, Face,
                                 FaceCluster, Person)
from framewise.contracts.embeddings import embedding_vector, l2_normalize
from framewise.faces.suggest import cluster_suggestions, _confidence, _contains_name


def _setup(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    return make_session_factory(eng)


def _face(s, v, fr, idx, emb, person_id=None, cluster_id=None, locked=False, flags=0):
    f = Face(video_id=v, frame_id=fr, det_index=idx, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
             crop_sha=f"{idx:064d}", embedding=embedding_vector(emb), quality_flags=flags,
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
                        centroid=embedding_vector(momv)); s.add(c); s.flush()
        s.commit()
        out = cluster_suggestions(s, [c.id])
        assert [g["person_id"] for g in out[c.id]] == [mom.id]
        assert out[c.id][0]["name"] == "Mom"
        assert out[c.id][0]["confidence"] == "strong"
        assert prov.id not in [g["person_id"] for g in out[c.id]]


def test_separator_normalization_preserves_complete_name_sequence():
    assert _contains_name("2025-Alice.Smith-Birthday", "Alice Smith")


def test_name_matching_rejects_partial_words():
    assert not _contains_name("Joanne Smithson", "Ann Smith")


def test_path_name_corroborates_face_candidate_with_separator_normalization(tmp_path):
    """Dropping path enrichment must remove path_name from this real suggestion."""
    Session = _setup(tmp_path)
    with Session() as s:
        src = Source(label="library", root_path="/media/library")
        s.add(src); s.flush()
        known_video = Video(source_id=src.id,
                            abs_path="/media/library/reference/known.mp4",
                            content_hash="known", filename="known.mp4")
        cluster_video = Video(source_id=src.id,
                              abs_path="/media/library/Trips/2025-Alice.Smith-Birthday/clip.mp4",
                              content_hash="cluster", filename="clip.mp4")
        s.add_all([known_video, cluster_video]); s.flush()
        known_frame = DetectionFrame(video_id=known_video.id, ts_seconds=1,
                                     image_sha="a" * 64)
        cluster_frame = DetectionFrame(video_id=cluster_video.id, ts_seconds=1,
                                       image_sha="b" * 64)
        s.add_all([known_frame, cluster_frame]); s.flush()

        embedding = l2_normalize(np.array([1.0] + [0.0] * 511,
                                           dtype=np.float32))
        person = Person(name="Alice Smith"); s.add(person); s.flush()
        for i in range(3):
            _face(s, known_video.id, known_frame.id, i, embedding,
                  person_id=person.id, locked=True)
        cluster = FaceCluster(size=2, status="unreviewed", version=1,
                              centroid=embedding_vector(embedding))
        s.add(cluster); s.flush()
        _face(s, cluster_video.id, cluster_frame.id, 10, embedding,
              cluster_id=cluster.id)
        s.commit()

        suggestion = cluster_suggestions(s, [cluster.id])[cluster.id][0]
        assert suggestion["match_reasons"] == ["face", "path_name"]


def test_path_name_promotes_a_face_candidate_within_its_confidence_band(tmp_path):
    """Removing corroboration ranking must leave the higher face score first."""
    Session = _setup(tmp_path)
    with Session() as s:
        src = Source(label="library", root_path="/media/library")
        s.add(src); s.flush()
        known_video = Video(source_id=src.id,
                            abs_path="/media/library/reference/known.mp4",
                            content_hash="known-ranking", filename="known.mp4")
        cluster_video = Video(source_id=src.id,
                              abs_path="/media/library/Path.Winner/clip.mp4",
                              content_hash="cluster-ranking", filename="clip.mp4")
        s.add_all([known_video, cluster_video]); s.flush()
        known_frame = DetectionFrame(video_id=known_video.id, ts_seconds=1,
                                     image_sha="c" * 64)
        cluster_frame = DetectionFrame(video_id=cluster_video.id, ts_seconds=1,
                                       image_sha="d" * 64)
        s.add_all([known_frame, cluster_frame]); s.flush()

        def axis(index):
            value = np.zeros(512, dtype=np.float32); value[index] = 1.0
            return value

        face_winner = Person(name="Face Winner")
        path_winner = Person(name="Path Winner")
        s.add_all([face_winner, path_winner]); s.flush()
        for i in range(3):
            _face(s, known_video.id, known_frame.id, i, axis(0),
                  person_id=face_winner.id, locked=True)
            _face(s, known_video.id, known_frame.id, i + 3, axis(1),
                  person_id=path_winner.id, locked=True)
        centroid = np.zeros(512, dtype=np.float32)
        centroid[0], centroid[1] = 0.41, 0.39
        centroid[2] = np.sqrt(1.0 - 0.41 ** 2 - 0.39 ** 2)
        cluster = FaceCluster(size=1, status="unreviewed", version=1,
                              centroid=embedding_vector(centroid))
        s.add(cluster); s.flush()
        _face(s, cluster_video.id, cluster_frame.id, 10, centroid,
              cluster_id=cluster.id)
        s.commit()

        suggestions = cluster_suggestions(s, [cluster.id])[cluster.id]
        assert [item["person_id"] for item in suggestions[:2]] == [
            path_winner.id, face_winner.id,
        ]
        assert [item["confidence"] for item in suggestions[:2]] == [
            "likely", "likely",
        ]


def test_path_name_does_not_cross_the_face_confidence_band(tmp_path):
    Session = _setup(tmp_path)
    with Session() as s:
        src = Source(label="library", root_path="/media/library")
        s.add(src); s.flush()
        known_video = Video(source_id=src.id,
                            abs_path="/media/library/reference/known.mp4",
                            content_hash="known-band", filename="known.mp4")
        cluster_video = Video(source_id=src.id,
                              abs_path="/media/library/Possible.Person/clip.mp4",
                              content_hash="cluster-band", filename="clip.mp4")
        s.add_all([known_video, cluster_video]); s.flush()
        known_frame = DetectionFrame(video_id=known_video.id, ts_seconds=1,
                                     image_sha="e" * 64)
        cluster_frame = DetectionFrame(video_id=cluster_video.id, ts_seconds=1,
                                       image_sha="f" * 64)
        s.add_all([known_frame, cluster_frame]); s.flush()

        likely = Person(name="Likely Person")
        possible = Person(name="Possible Person")
        s.add_all([likely, possible]); s.flush()
        axes = np.eye(3, 512, dtype=np.float32)
        for i in range(3):
            _face(s, known_video.id, known_frame.id, i, axes[0],
                  person_id=likely.id, locked=True)
            _face(s, known_video.id, known_frame.id, i + 3, axes[1],
                  person_id=possible.id, locked=True)
        centroid = np.zeros(512, dtype=np.float32)
        centroid[0], centroid[1] = 0.40, 0.37
        centroid[2] = np.sqrt(1.0 - 0.40 ** 2 - 0.37 ** 2)
        cluster = FaceCluster(size=1, status="unreviewed", version=1,
                              centroid=embedding_vector(centroid))
        s.add(cluster); s.flush()
        _face(s, cluster_video.id, cluster_frame.id, 10, centroid,
              cluster_id=cluster.id)
        s.commit()

        suggestions = cluster_suggestions(s, [cluster.id])[cluster.id]
        assert [item["person_id"] for item in suggestions[:2]] == [
            likely.id, possible.id,
        ]
        assert suggestions[1]["match_reasons"] == ["face", "path_name"]


def test_path_outside_configured_source_root_adds_no_evidence(tmp_path):
    Session = _setup(tmp_path)
    with Session() as s:
        src = Source(label="library", root_path="/media/library")
        s.add(src); s.flush()
        video = Video(source_id=src.id,
                      abs_path="/media/Alice.Smith/clip.mp4",
                      content_hash="outside", filename="clip.mp4")
        s.add(video); s.flush()
        frame = DetectionFrame(video_id=video.id, ts_seconds=1,
                               image_sha="1" * 64)
        s.add(frame); s.flush()
        embedding = l2_normalize(np.array([1.0] + [0.0] * 511,
                                           dtype=np.float32))
        person = Person(name="Alice Smith"); s.add(person); s.flush()
        for i in range(3):
            _face(s, video.id, frame.id, i, embedding,
                  person_id=person.id, locked=True)
        cluster = FaceCluster(size=1, status="unreviewed", version=1,
                              centroid=embedding_vector(embedding))
        s.add(cluster); s.flush()
        _face(s, video.id, frame.id, 10, embedding, cluster_id=cluster.id)
        s.commit()

        suggestion = cluster_suggestions(s, [cluster.id])[cluster.id][0]
        assert suggestion["match_reasons"] == ["face"]


def test_no_confirmed_people_yields_empty(tmp_path):
    Session = _setup(tmp_path)
    with Session() as s:
        v, fr = _scaffold(s)
        momv = l2_normalize(np.array([1.0] + [0.0]*511, dtype=np.float32))
        c = FaceCluster(size=2, status="unreviewed", version=1,
                        centroid=embedding_vector(momv)); s.add(c); s.flush()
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
                        centroid=embedding_vector(blend)); s.add(c); s.flush()
        s.commit()
        out = cluster_suggestions(s, [c.id], top_k=2)
        result = out[c.id]
        assert result[0]["person_id"] == people[0].id          # closest first
        assert len(result) <= 2                                  # top_k respected
        assert people[2].id not in [g["person_id"] for g in result]  # below floor, excluded
        scores = [g["score"] for g in result]
        assert scores == sorted(scores, reverse=True)            # descending

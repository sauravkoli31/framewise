from framewise.db.models import (
    DetectionFrame,
    Face,
    FaceCluster,
    Person,
    PersonReference,
    Source,
    Video,
)
from framewise.db.session import make_session_factory

from api._helpers import make_client


def _clear():
    from framewise.api.deps import get_engine

    get_engine.cache_clear()


def test_identity_attention_groups_confident_matches(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            source = Source(label="Library", root_path="/library")
            s.add(source)
            s.flush()
            videos = [
                Video(source_id=source.id, abs_path=f"/{i}.mp4", content_hash=f"h{i}", filename=f"{i}.mp4")
                for i in range(3)
            ]
            s.add_all(videos)
            s.flush()
            frames = [
                DetectionFrame(video_id=video.id, ts_seconds=1, image_sha=f"{i + 1:064d}")
                for i, video in enumerate(videos)
            ]
            s.add_all(frames)
            s.flush()

            mom = Person(name="Mom", cover_crop_sha="aa" * 32)
            dad = Person(name="Dad", cover_crop_sha="bb" * 32)
            s.add_all([mom, dad])
            s.flush()
            # Both people are confirmed. Mom has a ready reference; Dad does not.
            s.add(PersonReference(person_id=mom.id, status="ready", crop_sha="cc" * 32))
            s.add(Face(video_id=videos[0].id, frame_id=frames[0].id, det_index=0,
                       bbox=[0.0, 0.0, 1.0, 1.0], det_score=.9, crop_sha="dd" * 32,
                       person_id=dad.id, locked=True))

            clusters = [FaceCluster(size=1, status="unreviewed") for _ in range(3)]
            s.add_all(clusters)
            s.flush()
            for i, cluster in enumerate(clusters):
                s.add(Face(video_id=videos[i].id, frame_id=frames[i].id, det_index=i + 1,
                           bbox=[0.0, 0.0, 1.0, 1.0], det_score=.9, crop_sha=f"{i + 10:064d}",
                           cluster_id=cluster.id))
            s.commit()
            mom_id, dad_id = mom.id, dad.id
            cluster_ids = [cluster.id for cluster in clusters]

        from framewise.faces import suggest

        def fake_suggestions(_session, ids):
            assert ids == cluster_ids
            return {
                ids[0]: [{"person_id": mom_id, "name": "Mom", "score": .91,
                          "confidence": "strong"}],
                ids[1]: [{"person_id": mom_id, "name": "Mom", "score": .82,
                          "confidence": "likely"}],
                ids[2]: [{"person_id": dad_id, "name": "Dad", "score": .65,
                          "confidence": "possible"}],
            }

        monkeypatch.setattr(suggest, "cluster_suggestions", fake_suggestions)
        response = client.get("/api/identity/attention")
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        assert data["summary"] == {
            "review_total": 3,
            "confident_total": 2,
            "people_missing_references": 1,
        }
        assert data["likely_people"] == [{
            "person_id": mom_id,
            "name": "Mom",
            "cover_crop_sha": "aa" * 32,
            "group_count": 2,
            "top_confidence": "strong",
        }]
        assert data["missing_references"] == [{
            "person_id": dad_id,
            "name": "Dad",
            "cover_crop_sha": "bb" * 32,
            "video_count": 1,
        }]
    finally:
        _clear()


def test_identity_attention_empty_state(monkeypatch, tmp_path):
    client, _eng = make_client(monkeypatch, tmp_path)
    try:
        response = client.get("/api/identity/attention")
        assert response.status_code == 200, response.text
        assert response.json()["data"] == {
            "summary": {
                "review_total": 0,
                "confident_total": 0,
                "people_missing_references": 0,
            },
            "likely_people": [],
            "missing_references": [],
        }
    finally:
        _clear()

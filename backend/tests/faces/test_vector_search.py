import numpy as np
from sqlalchemy.orm import Session

from framewise.contracts.embeddings import embedding_vector
from framewise.db.models import Base, DetectionFrame, Face, Source, Video
from framewise.db.session import make_engine


def _unit_with_cosine(cosine: float) -> list[float]:
    vector = np.zeros(512, dtype=np.float32)
    vector[0] = cosine
    vector[1] = np.sqrt(1.0 - cosine * cosine)
    return embedding_vector(vector)


def test_shortlist_uses_cosine_candidates_then_exactly_reranks(tmp_db_url):
    from framewise.faces.vector_search import shortlist_face_ids

    engine = make_engine(tmp_db_url)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        source = Source(label="source", root_path="/media")
        session.add(source)
        session.flush()
        video = Video(
            source_id=source.id,
            abs_path="/media/a.mp4",
            content_hash="hash",
            filename="a.mp4",
        )
        session.add(video)
        session.flush()
        frame = DetectionFrame(video_id=video.id, ts_seconds=1, image_sha="a" * 64)
        session.add(frame)
        session.flush()

        faces = []
        for index, cosine in enumerate((0.50, 0.95, 0.60, 0.80)):
            face = Face(
                video_id=video.id,
                frame_id=frame.id,
                det_index=index,
                bbox=[0, 0, 1, 1],
                det_score=0.9,
                crop_sha=f"{index:064d}",
                embedding=_unit_with_cosine(cosine),
                quality_flags=0,
                aligned=True,
                ignored=False,
            )
            session.add(face)
            faces.append(face)
        session.commit()
        expected = [faces[1].id, faces[3].id, faces[2].id]

        query = np.zeros(512, dtype=np.float32)
        query[0] = 1.0
        ids, truncated = shortlist_face_ids(
            session,
            np.stack([query]),
            candidate_limit=3,
            cosine_floor=0.4,
        )

    assert ids == expected
    assert truncated is True
    engine.dispose()

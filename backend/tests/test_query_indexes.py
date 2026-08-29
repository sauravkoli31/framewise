from sqlalchemy import text

from framewise.db.models import Base
from framewise.db.session import make_engine


def _index_definitions(engine) -> dict[str, str]:
    with engine.connect() as connection:
        return dict(
            connection.execute(
                text(
                    "SELECT indexname, indexdef FROM pg_indexes "
                    "WHERE schemaname = current_schema()"
                )
            ).all()
        )


def test_metadata_creates_relational_vector_and_trigram_indexes(test_schema_url):
    engine = make_engine(test_schema_url)
    Base.metadata.create_all(engine)
    definitions = _index_definitions(engine)

    for name in (
        "ix_videos_abs_path",
        "ix_jobs_type_status",
        "ix_faces_locked_person",
        "ix_watch_history_watched_at",
    ):
        assert name in definitions

    hnsw = definitions["ix_faces_embedding_hnsw"].lower()
    assert "using hnsw" in hnsw
    assert "vector_cosine_ops" in hnsw
    assert "quality_flags = 0" in hnsw and "ignored = false" in hnsw

    assert "gin_trgm_ops" in definitions["ix_videos_filename_trgm"].lower()
    assert "gin_trgm_ops" in definitions["ix_people_name_trgm"].lower()

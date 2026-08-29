import os
import numpy as np
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session
from framewise.contracts.embeddings import embedding_vector
from framewise.db.models import Base, PersonReference, ReferenceSearch
from framewise.contracts.enums import JobType
from framewise.contracts.payloads import PAYLOAD_MODELS
from framewise.config import Settings

def _session():
    eng = create_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng); return Session(eng), eng

def test_reference_has_bbox_and_dims():
    s, _ = _session()
    ref = PersonReference(
        status="ready",
        bbox=[1.0, 2.0, 3.0, 4.0],
        embedding=embedding_vector(np.arange(1, 513, dtype=np.float32)),
        image_w=640,
        image_h=480,
    )
    s.add(ref); s.commit(); got = s.get(PersonReference, ref.id)
    assert got.bbox == [1.0, 2.0, 3.0, 4.0]
    assert len(got.embedding) == 512
    assert got.image_w == 640 and got.image_h == 480

def test_reference_search_roundtrip():
    s, _ = _session()
    search = ReferenceSearch(reference_ids="[1, 2]", status="pending", scanned=0, total=0)
    s.add(search); s.commit(); got = s.get(ReferenceSearch, search.id)
    assert got.status == "pending" and got.reference_ids == "[1, 2]"
    assert got.result is None and got.person_id is None

def test_faces_scan_index_exists():
    _, eng = _session()
    idx = {i["name"] for i in inspect(eng).get_indexes("faces")}
    assert "ix_faces_match_scan" in idx

def test_match_reference_job_type_and_payload():
    assert JobType.MATCH_REFERENCE.value == "match_reference"
    assert PAYLOAD_MODELS[JobType.MATCH_REFERENCE](search_id=5).search_id == 5

def test_ref_det_threshold_default():
    assert Settings().ref_det_threshold == 0.80

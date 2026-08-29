import pytest
from fastapi.testclient import TestClient

from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, FaceCluster
from framewise.db.session import make_session_factory


PAGE = 50


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "media"))
    (tmp_path / "media").mkdir()
    get_engine.cache_clear()
    engine = get_engine()
    Base.metadata.create_all(engine)
    yield TestClient(create_app(serve_spa=False), base_url="http://localhost",
                     raise_server_exceptions=False)
    get_engine.cache_clear()


@pytest.fixture()
def seeded_clusters(client):
    """More than one page, with largest ordering opposite of ID/score ordering."""
    with make_session_factory(get_engine())() as session:
        clusters = []
        for size in range(PAGE + 3, 0, -1):
            cluster = FaceCluster(size=size, status="unreviewed", version=1)
            session.add(cluster)
            session.flush()
            clusters.append(cluster.id)
        session.commit()
    return clusters


@pytest.fixture()
def scored_suggestions(monkeypatch, seeded_clusters):
    scores = {cid: float(cid) for cid in seeded_clusters}
    monkeypatch.setattr(
        "framewise.faces.suggest.cluster_suggestions",
        lambda _session, ids: {
            cid: [{"person_id": 1, "name": "Known", "score": scores[cid],
                   "confidence": "strong"}]
            for cid in ids
        },
    )
    return scores


def test_review_match_sort_is_global_across_cursor_pages(client, seeded_clusters,
                                                         scored_suggestions):
    """Sorting only the first SQL page would put the wrong IDs on page one."""
    first = client.get("/api/clusters/review", params={"sort": "match"}).json()["data"]
    second = client.get(
        "/api/clusters/review",
        params={"sort": "match", "cursor": first["next_cursor"]},
    ).json()["data"]

    expected = sorted(seeded_clusters, reverse=True)
    assert [row["cluster_id"] for row in first["items"]] == expected[:PAGE]
    assert [row["cluster_id"] for row in second["items"]] == expected[PAGE:]
    assert {row["cluster_id"] for row in first["items"]}.isdisjoint(
        row["cluster_id"] for row in second["items"])


def test_review_rejects_unknown_sort(client):
    response = client.get("/api/clusters/review", params={"sort": "unknown"})
    assert response.status_code == 422


def test_review_omitted_sort_keeps_largest_order(client, seeded_clusters,
                                                  scored_suggestions):
    data = client.get("/api/clusters/review").json()["data"]
    assert [row["cluster_id"] for row in data["items"]] == seeded_clusters[:PAGE]


def test_suggested_person_precedes_sort_choice(client, seeded_clusters,
                                                scored_suggestions):
    largest = client.get(
        "/api/clusters/review",
        params={"suggested_person": 1, "sort": "largest"},
    ).json()["data"]
    match = client.get(
        "/api/clusters/review",
        params={"suggested_person": 1, "sort": "match"},
    ).json()["data"]

    expected = sorted(seeded_clusters, reverse=True)
    assert [row["cluster_id"] for row in largest["items"]] == expected[:PAGE]
    assert [row["cluster_id"] for row in match["items"]] == expected[:PAGE]

from datetime import datetime, timezone

from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import (
    Base, Source, Video, DetectionFrame, Face, Person, WatchHistory, FaceCluster,
)
from framewise.db.session import make_session_factory


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def _dt(y, mo, d):
    return datetime(y, mo, d, tzinfo=timezone.utc)


def _ids(resp):
    return [x["id"] for x in resp.json()["data"]["items"]]


def _seed(eng):
    """A small library with named people, clusters, varied containers/sizes/dates,
    and one watched video — enough to exercise every query param independently."""
    with make_session_factory(eng)() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        rahul = Person(name="Rahul Sharma"); mom = Person(name="Mom")
        s.add_all([rahul, mom]); s.flush()
        # explicit cluster ids so faces' cluster_id FK resolves (FK enforcement is on)
        c10 = FaceCluster(id=10); c11 = FaceCluster(id=11)
        s.add_all([c10, c11]); s.flush()

        def vid(name, container=None, size=None, created=None, duration=None):
            v = Video(source_id=src.id, abs_path=f"/{name}", content_hash=name, filename=name,
                      status="ready", container=container, size=size, fs_created=created,
                      duration=duration)
            s.add(v); s.flush()
            fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a" * 64)
            s.add(fr); s.flush()
            return v, fr

        i = [0]

        def face(v, fr, person=None, cluster=None, ignored=False):
            i[0] += 1
            # A person assignment here simulates a user-confirmed person => locked,
            # so it surfaces in name-search and /people (provisional persons don't).
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=i[0], bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                       crop_sha=f"{i[0]:064d}", quality_flags=0, aligned=True,
                       person_id=(person.id if person else None),
                       locked=bool(person), cluster_id=cluster, ignored=ignored))

        # v1: filename "vacation.mp4", Rahul + Mom, cluster 10, big, newest, longest
        v1, f1 = vid("vacation.mp4", "mp4", 5_000_000_000, _dt(2025, 1, 1), 300.0)
        face(v1, f1, person=rahul, cluster=10); face(v1, f1, person=mom, cluster=11)
        # v2: filename "rahul.mov", Rahul only, cluster 10, small, oldest, short
        v2, f2 = vid("rahul.mov", "mov", 1_000_000, _dt(2020, 1, 1), 30.0)
        face(v2, f2, person=rahul, cluster=10)
        # v3: filename "beach_day.mkv", Mom only (also an *ignored* Rahul face), cluster 11, medium
        v3, f3 = vid("beach_day.mkv", "mkv", 2_000_000_000, _dt(2023, 6, 1), 120.0)
        face(v3, f3, person=mom, cluster=11)
        face(v3, f3, person=rahul, cluster=10, ignored=True)   # ignored => must not match q/people
        # v4: no people; container null but extension implies mp4; no fs_created
        v4, f4 = vid("orphan.mp4", None, 500, None, 10.0)
        s.commit()
        return {
            "rahul": rahul.id, "mom": mom.id,
            "v1": v1.id, "v2": v2.id, "v3": v3.id, "v4": v4.id,
        }


# --- q (search) --------------------------------------------------------------

def test_q_matches_filename_and_person_name(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        d = _seed(eng)
        # filename substring
        assert _ids(client.get("/api/videos?q=beach")) == [d["v3"]]
        # person name (Mom) -> videos containing Mom via a non-ignored face
        mom = set(_ids(client.get("/api/videos?q=mom")))
        assert mom == {d["v1"], d["v3"]}
        # ignored Rahul face on v3 must NOT make v3 match a Rahul person search
        rahul = set(_ids(client.get("/api/videos?q=rahul")))
        assert d["v3"] not in rahul                      # only the ignored Rahul face there
        assert {d["v1"], d["v2"]} <= rahul               # filename "rahul.mov" + Rahul-on-v1
    finally:
        get_engine.cache_clear()


def test_q_ranks_prefix_and_exact_before_substring(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            src = Source(label="s", root_path="/x"); s.add(src); s.flush()

            def vid(name):
                v = Video(source_id=src.id, abs_path=f"/{name}", content_hash=name,
                          filename=name, status="ready"); s.add(v); s.flush(); return v

            exact = vid("sun")              # exact match -> rank 0
            prefix = vid("sunset.mp4")      # prefix match -> rank 1
            substr = vid("my_sun_set.mp4")  # pure substring -> rank 2
            s.commit()
            order_expected = [exact.id, prefix.id, substr.id]
        got = _ids(client.get("/api/videos?q=sun"))
        assert got == order_expected
    finally:
        get_engine.cache_clear()


# --- clusters ----------------------------------------------------------------

def test_clusters_filter(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        d = _seed(eng)
        c10 = set(_ids(client.get("/api/videos?clusters=10")))
        assert c10 == {d["v1"], d["v2"]}                 # v3's cluster-10 face is ignored
        c11 = set(_ids(client.get("/api/videos?clusters=11")))
        assert c11 == {d["v1"], d["v3"]}
        # OR across two clusters
        both = set(_ids(client.get("/api/videos?clusters=10,11&match=OR")))
        assert both == {d["v1"], d["v2"], d["v3"]}
    finally:
        get_engine.cache_clear()


def test_out_of_range_cluster_id_is_ignored(monkeypatch, tmp_path):
    """PostgreSQL INTEGER ids outside int32 must not reach the bind layer."""
    client, eng = _client(monkeypatch, tmp_path)
    try:
        seeded = _seed(eng)
        response = client.get(f"/api/videos?clusters={2**31}")
        assert response.status_code == 200, response.text
        assert set(_ids(response)) == {
            seeded["v1"], seeded["v2"], seeded["v3"], seeded["v4"]
        }
    finally:
        get_engine.cache_clear()


# --- union match (people + clusters) -----------------------------------------

def test_mixed_people_and_clusters_AND(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        d = _seed(eng)
        # person=Mom AND cluster=10 -> only v1 (Mom AND a non-ignored cluster-10 face)
        r = _ids(client.get(f"/api/videos?people={d['mom']}&clusters=10&match=AND"))
        assert r == [d["v1"]]
        # OR across the same selectors -> v1, v2 (cluster10), v3 (Mom)
        o = set(_ids(client.get(f"/api/videos?people={d['mom']}&clusters=10&match=OR")))
        assert o == {d["v1"], d["v2"], d["v3"]}
    finally:
        get_engine.cache_clear()


def test_people_only_AND_unchanged(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        d = _seed(eng)
        r = _ids(client.get(f"/api/videos?people={d['rahul']},{d['mom']}&match=AND"))
        assert r == [d["v1"]]                            # only v1 has both (non-ignored)
    finally:
        get_engine.cache_clear()


# --- filetype ----------------------------------------------------------------

def test_filetype_container_and_extension_fallback(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        d = _seed(eng)
        mp4 = set(_ids(client.get("/api/videos?filetype=mp4")))
        # v1 container=mp4, v4 container null but filename ends .mp4
        assert mp4 == {d["v1"], d["v4"]}
        multi = set(_ids(client.get("/api/videos?filetype=mov,mkv")))
        assert multi == {d["v2"], d["v3"]}
        # case-insensitive
        upper = set(_ids(client.get("/api/videos?filetype=MP4")))
        assert upper == {d["v1"], d["v4"]}
    finally:
        get_engine.cache_clear()


def test_filetype_matches_ffprobe_multi_container(monkeypatch, tmp_path):
    """ffprobe stores container as a comma-joined format list, e.g.
    'mov,mp4,m4a,3gp,3g2,mj2' — never a bare 'mp4'. filetype=mp4 must still
    match such a video (via the filename extension and/or a container token).
    Regression for the live bug where these returned 0 items."""
    client, eng = _client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            src = Source(label="m", root_path="/m"); s.add(src); s.flush()
            v = Video(source_id=src.id, abs_path="/clip.mp4", content_hash="clip",
                      filename="clip.mp4", status="ready",
                      container="mov,mp4,m4a,3gp,3g2,mj2", size=1000)
            s.add(v); s.commit(); vid_id = v.id
        assert set(_ids(client.get("/api/videos?filetype=mp4"))) == {vid_id}
        assert set(_ids(client.get("/api/videos?filetype=mov"))) == {vid_id}
        assert _ids(client.get("/api/videos?filetype=mkv")) == []
    finally:
        get_engine.cache_clear()


def test_search_text_rejects_nul_before_database(monkeypatch, tmp_path):
    """PostgreSQL text binds cannot contain NUL, so reject it at the API edge."""
    client, _eng = _client(monkeypatch, tmp_path)
    try:
        for parameter in ("filetype", "q"):
            response = client.get("/api/videos", params={parameter: "\x00"})
            assert response.status_code == 422, (parameter, response.text)
    finally:
        get_engine.cache_clear()


# --- size bounds -------------------------------------------------------------

def test_size_min_max_bounds(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        d = _seed(eng)
        # >= 1.5GB -> v1 (5GB), v3 (2GB)
        big = set(_ids(client.get("/api/videos?size_min=1500000000")))
        assert big == {d["v1"], d["v3"]}
        # between 1MB and 2GB inclusive -> v2 (1MB), v3 (2GB)
        mid = set(_ids(client.get("/api/videos?size_min=1000000&size_max=2000000000")))
        assert mid == {d["v2"], d["v3"]}
        # absurd huge bound clamps, never 500s
        r = client.get("/api/videos?size_max=99999999999999999999999")
        assert r.status_code == 200
        assert {d["v1"], d["v2"], d["v3"], d["v4"]} <= set(_ids(r))
    finally:
        get_engine.cache_clear()


# --- sort --------------------------------------------------------------------

def test_sort_newest_and_oldest(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        d = _seed(eng)
        newest = _ids(client.get("/api/videos?sort=newest"))
        # v1 (2025) > v3 (2023) > v2 (2020) > v4 (null -> last)
        assert newest[:3] == [d["v1"], d["v3"], d["v2"]]
        assert newest[-1] == d["v4"]
        oldest = _ids(client.get("/api/videos?sort=oldest"))
        assert oldest[:3] == [d["v2"], d["v3"], d["v1"]]
        assert oldest[-1] == d["v4"]                     # null fs_created sinks last either way
    finally:
        get_engine.cache_clear()


def test_sort_longest(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        d = _seed(eng)
        longest = _ids(client.get("/api/videos?sort=longest"))
        assert longest == [d["v1"], d["v3"], d["v2"], d["v4"]]   # 300 > 120 > 30 > 10
    finally:
        get_engine.cache_clear()


def test_sort_largest(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        d = _seed(eng)
        largest = _ids(client.get("/api/videos?sort=largest"))
        assert largest == [d["v1"], d["v3"], d["v2"], d["v4"]]   # 5GB > 2GB > 1MB > 500
    finally:
        get_engine.cache_clear()


def test_sort_recent_watch(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        d = _seed(eng)
        with make_session_factory(eng)() as s:
            s.add(WatchHistory(video_id=d["v2"], watched_at=_dt(2025, 5, 1)))
            s.add(WatchHistory(video_id=d["v4"], watched_at=_dt(2025, 6, 1)))
            s.commit()
        recent = _ids(client.get("/api/videos?sort=recent_watch"))
        # watched first, most-recent first: v4 (Jun) > v2 (May); unwatched after
        assert recent[:2] == [d["v4"], d["v2"]]
        assert set(recent[2:]) == {d["v1"], d["v3"]}     # unwatched sink last
    finally:
        get_engine.cache_clear()


# --- card serializer ---------------------------------------------------------

def test_card_has_size_and_fs_created(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        d = _seed(eng)
        # legacy database stores naive datetimes; read back the stored value to compare exactly
        with make_session_factory(eng)() as s:
            stored = s.get(Video, d["v1"]).fs_created.isoformat()
        items = {x["id"]: x for x in client.get("/api/videos").json()["data"]["items"]}
        v1 = items[d["v1"]]
        assert v1["size"] == 5_000_000_000
        assert v1["fs_created"] == stored
        assert v1["fs_created"].startswith("2025-01-01T00:00:00")
        # null fs_created serializes as None; size present too
        v4 = items[d["v4"]]
        assert v4["fs_created"] is None
        assert v4["size"] == 500
        # existing fields still present
        assert {"id", "filename", "thumb_sha", "status", "playable", "duration"} <= set(v1)
    finally:
        get_engine.cache_clear()


# --- pagination (page param + totals) ---------------------------------------

def test_pagination_page_param_slices_and_reports_totals(monkeypatch, tmp_path):
    """`?page=N` returns the Nth PAGE-sized slice; the response carries `total`
    (all matching rows), `pages` (ceil), and `page` (1-indexed echo)."""
    from framewise.api.routers.videos import PAGE
    client, eng = _client(monkeypatch, tmp_path)
    try:
        n = PAGE + 5
        with make_session_factory(eng)() as s:
            src = Source(label="s", root_path="/x"); s.add(src); s.flush()
            for i in range(n):
                s.add(Video(source_id=src.id, abs_path=f"/v{i}", content_hash=f"v{i}",
                            filename=f"v{i}.mp4", status="ready"))
            s.commit()
        d1 = client.get("/api/videos").json()["data"]
        assert d1["total"] == n
        assert d1["pages"] == 2          # ceil(65 / 60)
        assert d1["page"] == 1
        assert len(d1["items"]) == PAGE
        d2 = client.get("/api/videos?page=2").json()["data"]
        assert d2["page"] == 2
        assert len(d2["items"]) == n - PAGE   # remainder on the last page
        ids1 = [x["id"] for x in d1["items"]]
        ids2 = [x["id"] for x in d2["items"]]
        assert set(ids1).isdisjoint(ids2)            # no overlap between pages
        assert len(set(ids1) | set(ids2)) == n       # together they cover everything
    finally:
        get_engine.cache_clear()


def test_total_and_pages_reflect_the_active_filters(monkeypatch, tmp_path):
    """`total`/`pages` count the filtered result set, not the whole library."""
    client, eng = _client(monkeypatch, tmp_path)
    try:
        d = _seed(eng)
        data = client.get("/api/videos?clusters=10").json()["data"]
        assert data["total"] == 2                     # v1, v2 (v3's cluster-10 face is ignored)
        assert data["pages"] == 1
        assert data["page"] == 1
    finally:
        get_engine.cache_clear()


# --- combinations / regression ----------------------------------------------

def test_q_plus_filetype_plus_size_combine_with_AND(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        d = _seed(eng)
        # q=mom (v1,v3) AND filetype=mkv (v3) AND size>=1GB (v1,v3) -> v3
        r = _ids(client.get("/api/videos?q=mom&filetype=mkv&size_min=1000000000"))
        assert r == [d["v3"]]
    finally:
        get_engine.cache_clear()


# --- pagination robustness (out-of-range page / hostile cursors) -------------

def test_huge_page_returns_empty_200_not_500(monkeypatch, tmp_path):
    """An absurd `page` must clamp (empty page), not overflow the OFFSET bind."""
    client, eng = _client(monkeypatch, tmp_path)
    try:
        _seed(eng)
        r = client.get(f"/api/videos?page={10**30}")
        assert r.status_code == 200, r.text
        d = r.json()["data"]
        assert d["items"] == [] and d["next_cursor"] is None
    finally:
        get_engine.cache_clear()


def test_negative_and_huge_cursors_fall_back_to_first_page(monkeypatch, tmp_path):
    """base64('-1') would emit a negative OFFSET (a Postgres error); a huge
    cursor would overflow the bind. Both must decode as invalid -> offset 0."""
    import base64
    client, eng = _client(monkeypatch, tmp_path)
    try:
        _seed(eng)
        first = _ids(client.get("/api/videos"))
        for raw in (b"-1", str(10**30).encode()):
            cur = base64.urlsafe_b64encode(raw).decode()
            r = client.get(f"/api/videos?cursor={cur}")
            assert r.status_code == 200, r.text
            assert _ids(r) == first          # treated as no/invalid cursor
    finally:
        get_engine.cache_clear()

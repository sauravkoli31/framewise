import json
import threading
import time

import httpx
import uvicorn
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video, Job, JobLog
from framewise.db.session import make_session_factory


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "m")); (tmp_path / "m").mkdir()
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def _seed(eng):
    with make_session_factory(eng)() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="clip.mp4"); s.add(v); s.flush()
        s.add(Job(type="probe", payload=f'{{"video_id": {v.id}}}', status="running"))
        s.add(JobLog(job_id=1, video_id=v.id, kind="probe", level="info", message="started"))
        s.add(JobLog(job_id=1, video_id=v.id, kind="probe", level="error", message="boom"))
        s.commit()


def test_activity_snapshot_and_jobs(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path); _seed(eng)
    try:
        a = client.get("/api/activity").json()["data"]
        assert a["totals"]["running"] == 1
        assert a["running"][0]["filename"] == "clip.mp4"
        assert [l["message"] for l in a["logs"]] == ["started", "boom"]
        j = client.get("/api/jobs").json()["data"]
        assert j["running"][0]["type"] == "probe" and "logs" not in j
    finally:
        get_engine.cache_clear()


def test_logs_cursor(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path); _seed(eng)
    try:
        first = client.get("/api/jobs/logs").json()["data"]
        assert len(first["logs"]) == 2
        nxt = client.get(f"/api/jobs/logs?after_id={first['last_log_id']}").json()["data"]
        assert nxt["logs"] == []
    finally:
        get_engine.cache_clear()


def test_stream_sends_an_event(monkeypatch, tmp_path):
    """Test SSE via a real uvicorn server in a background thread (required because
    Starlette's sync TestClient buffers the entire response body before returning,
    which hangs on infinite SSE generators)."""
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "m")); (tmp_path / "m").mkdir()
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    _seed(eng)

    # pick a free port
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    app = create_app(serve_spa=False)
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error", ws="none")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    try:
        thread.start()
        # wait for the server to be ready (assert it actually came up, so a slow/
        # failed start fails clearly here rather than as a confusing ConnectionError)
        base_url = f"http://127.0.0.1:{port}"
        ready = False
        for _ in range(50):
            try:
                httpx.get(f"{base_url}/api/health", timeout=0.5)
                ready = True
                break
            except Exception:
                time.sleep(0.1)
        assert ready, "uvicorn SSE test server did not become ready"

        with httpx.stream("GET", f"{base_url}/api/activity/stream", timeout=5.0) as r:
            assert r.status_code == 200
            assert r.headers["content-type"].startswith("text/event-stream")
            for line in r.iter_lines():
                if line.startswith("data: "):
                    snap = json.loads(line[len("data: "):])
                    assert snap["totals"]["running"] == 1
                    break  # got the first frame; closing the stream cancels the generator
    finally:
        server.should_exit = True
        get_engine.cache_clear()

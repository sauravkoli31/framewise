import json
import socket
import threading
import time

import httpx
import uvicorn
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base


def test_progress_stream_sends_a_snapshot(monkeypatch, tmp_path):
    """SSE progress stream pushes the (un-enveloped) progress snapshot. Uses a real
    uvicorn server in a thread because the sync TestClient buffers infinite SSE
    generators (same approach as the activity-stream test)."""
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "m")); (tmp_path / "m").mkdir()
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    app = create_app(serve_spa=False)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port,
                                           log_level="error", ws="none"))
    thread = threading.Thread(target=server.run, daemon=True)
    try:
        thread.start()
        base = f"http://127.0.0.1:{port}"
        ready = False
        for _ in range(50):
            try:
                httpx.get(f"{base}/api/health", timeout=0.5); ready = True; break
            except Exception:
                time.sleep(0.1)
        assert ready, "uvicorn SSE test server did not become ready"

        with httpx.stream("GET", f"{base}/api/progress/stream", timeout=5.0) as r:
            assert r.status_code == 200
            assert r.headers["content-type"].startswith("text/event-stream")
            for line in r.iter_lines():
                if line.startswith("data: "):
                    snap = json.loads(line[len("data: "):])
                    assert {"totals", "sources", "rates"} <= snap.keys()
                    break  # first frame received; closing the stream cancels the gen
    finally:
        server.should_exit = True

from framewise.contracts.envelope import ok, error, encode_cursor, decode_cursor, Page


def test_ok_and_error_shapes():
    assert ok({"a": 1}) == {"ok": True, "data": {"a": 1}}
    e = error("cluster_superseded", "changed")
    assert e == {"ok": False, "error": {"code": "cluster_superseded", "message": "changed"}}


def test_cursor_roundtrip():
    assert decode_cursor(encode_cursor(42)) == 42
    assert decode_cursor(None) is None


def test_page_model():
    p = Page(items=[1, 2], next_cursor="abc")
    assert p.model_dump() == {"items": [1, 2], "next_cursor": "abc"}

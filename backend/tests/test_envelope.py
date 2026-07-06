from framewise.contracts.envelope import ok, error, encode_cursor, decode_cursor, Page


def test_ok_and_error_shapes():
    assert ok({"a": 1}) == {"ok": True, "data": {"a": 1}}
    e = error("cluster_superseded", "changed")
    assert e == {"ok": False, "error": {"code": "cluster_superseded", "message": "changed"}}


def test_cursor_roundtrip():
    assert decode_cursor(encode_cursor(42)) == 42
    assert decode_cursor(None) is None


def test_decode_cursor_rejects_out_of_range_offsets():
    # Values encode_cursor could never have produced decode to None (callers
    # map None to offset 0) instead of feeding the DB a bad OFFSET bind.
    assert decode_cursor(encode_cursor(-1)) is None
    assert decode_cursor(encode_cursor(2**63)) is None
    assert decode_cursor(encode_cursor(0)) == 0
    assert decode_cursor(encode_cursor(2**63 - 1)) == 2**63 - 1


def test_page_model():
    p = Page(items=[1, 2], next_cursor="abc")
    assert p.model_dump() == {"items": [1, 2], "next_cursor": "abc"}

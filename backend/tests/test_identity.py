from framewise.contracts.identity import content_hash, quick_signature


def test_content_hash_is_deterministic_and_content_sensitive(tmp_path):
    a = tmp_path / "a.bin"; a.write_bytes(b"hello world" * 1000)
    b = tmp_path / "b.bin"; b.write_bytes(b"hello world" * 1000)
    c = tmp_path / "c.bin"; c.write_bytes(b"different")
    assert content_hash(a) == content_hash(b)
    assert content_hash(a) != content_hash(c)
    assert len(content_hash(a)) == 16  # xxhash64 hex


def test_quick_signature_changes_with_size(tmp_path):
    a = tmp_path / "a.bin"; a.write_bytes(b"x" * 10)
    sig1 = quick_signature(a)
    a.write_bytes(b"x" * 20)
    assert quick_signature(a)[0] != sig1[0]

from framewise.contracts.identity import content_hash, quick_signature, sha256_file
from framewise.contracts.paths import is_valid_sha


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


def test_sha256_file_is_deterministic(tmp_path):
    a = tmp_path / "a.bin"; a.write_bytes(b"hello world" * 1000)
    b = tmp_path / "b.bin"; b.write_bytes(b"hello world" * 1000)
    assert sha256_file(a) == sha256_file(b)


def test_sha256_file_is_content_sensitive(tmp_path):
    a = tmp_path / "a.bin"; a.write_bytes(b"hello world" * 1000)
    c = tmp_path / "c.bin"; c.write_bytes(b"different content")
    assert sha256_file(a) != sha256_file(c)


def test_sha256_file_length_is_64(tmp_path):
    f = tmp_path / "f.bin"; f.write_bytes(b"some data")
    assert len(sha256_file(f)) == 64


def test_sha256_file_passes_is_valid_sha(tmp_path):
    f = tmp_path / "f.bin"; f.write_bytes(b"artifact content")
    assert is_valid_sha(sha256_file(f))

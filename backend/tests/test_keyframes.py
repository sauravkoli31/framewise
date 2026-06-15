from framewise.media import keyframes as K


def test_split_mjpeg_stream_separates_concatenated_jpegs():
    # Three minimal "JPEGs": each starts FFD8 and ends FFD9, with arbitrary
    # payload bytes in between (including a non-marker 0xFF to prove we don't
    # split on stray 0xFF bytes).
    j1 = b"\xff\xd8" + b"AAA\xff\x00" + b"\xff\xd9"
    j2 = b"\xff\xd8" + b"BBBB" + b"\xff\xd9"
    j3 = b"\xff\xd8" + b"C" + b"\xff\xd9"
    out = K.split_mjpeg_stream(j1 + j2 + j3)
    assert out == [j1, j2, j3]


def test_split_mjpeg_stream_ignores_trailing_partial_frame():
    j1 = b"\xff\xd8" + b"AAA" + b"\xff\xd9"
    partial = b"\xff\xd8" + b"no-eoi-here"
    assert K.split_mjpeg_stream(j1 + partial) == [j1]


def test_split_mjpeg_stream_empty():
    assert K.split_mjpeg_stream(b"") == []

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


def test_parse_showinfo_pts_extracts_ordered_timestamps():
    # Representative ffmpeg `showinfo` stderr (two output frames).
    stderr = (
        "[Parsed_showinfo_1 @ 0x600] config in time_base: 1/12800\n"
        "[Parsed_showinfo_1 @ 0x600] n:   0 pts:      0 pts_time:0       "
        "duration: 1 pos: 48 fmt:yuvj420p\n"
        "[Parsed_showinfo_1 @ 0x600] n:   1 pts:  25600 pts_time:2.0     "
        "duration: 1 pos: 9001 fmt:yuvj420p\n"
    )
    assert K.parse_showinfo_pts(stderr) == [0.0, 2.0]


def test_parse_showinfo_pts_none_when_no_frames():
    assert K.parse_showinfo_pts("no showinfo lines here") == []

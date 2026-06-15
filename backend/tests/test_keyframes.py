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


def test_select_passthrough_when_between_floor_and_cap():
    # 10 keyframes over 100s; floor = min(round(100/4), 30) = 25 -> 10 < 25,
    # so this would be linear. Use a denser set to exercise pass-through:
    kf = [float(i) for i in range(0, 100, 2)]  # 50 keyframes over 100s
    sel = K.select_detection_frames(kf, duration=100.0, cap=600,
                                    floor_step=4.0, floor_max=30)
    assert sel.mode == "keyframe"
    assert sel.keep_indices == tuple(range(50))  # all kept (50 <= cap)


def test_select_thins_to_cap_evenly():
    kf = [float(i) for i in range(1182)]  # dense keyframes
    sel = K.select_detection_frames(kf, duration=5778.0, cap=600,
                                    floor_step=4.0, floor_max=30)
    assert sel.mode == "keyframe"
    assert len(sel.keep_indices) <= 600
    # even stride, spread across the whole set (first and a late index kept)
    assert sel.keep_indices[0] == 0
    assert sel.keep_indices[-1] >= 1000
    assert sel.keep_indices == tuple(sorted(set(sel.keep_indices)))  # strictly increasing


def test_select_falls_back_to_linear_when_keyframes_below_floor():
    kf = [0.0, 30.0, 60.0]  # 3 sparse keyframes over a 120s video
    sel = K.select_detection_frames(kf, duration=120.0, cap=600,
                                    floor_step=4.0, floor_max=30)
    assert sel.mode == "linear"
    assert sel.keep_indices == ()
    assert sel.floor == 30  # min(round(120/4)=30, 30)


def test_select_short_video_floor_is_small():
    sel = K.select_detection_frames([], duration=4.0, cap=600,
                                    floor_step=4.0, floor_max=30)
    assert sel.mode == "linear"
    assert sel.floor == 1  # min(round(4/4)=1, 30)


import pytest


@pytest.fixture(autouse=True)
def _clear_hwaccel_cache():
    K._available_hwaccels.cache_clear()
    yield
    K._available_hwaccels.cache_clear()


def test_detect_hwaccel_auto_picks_preferred_available(monkeypatch):
    monkeypatch.delenv("FRAMEWISE_FFMPEG_HWACCEL", raising=False)
    monkeypatch.setattr(K, "_available_hwaccels", lambda: ("vaapi", "videotoolbox"))
    # videotoolbox ranks above vaapi in _HWACCEL_PREFERENCE
    assert K.detect_hwaccel() == "videotoolbox"


def test_detect_hwaccel_none_when_env_none(monkeypatch):
    monkeypatch.setenv("FRAMEWISE_FFMPEG_HWACCEL", "none")
    monkeypatch.setattr(K, "_available_hwaccels", lambda: ("videotoolbox",))
    assert K.detect_hwaccel() is None


def test_detect_hwaccel_explicit_requires_availability(monkeypatch):
    monkeypatch.setenv("FRAMEWISE_FFMPEG_HWACCEL", "cuda")
    monkeypatch.setattr(K, "_available_hwaccels", lambda: ("videotoolbox",))
    assert K.detect_hwaccel() is None  # cuda not available here
    monkeypatch.setattr(K, "_available_hwaccels", lambda: ("cuda",))
    assert K.detect_hwaccel() == "cuda"


def test_detect_hwaccel_auto_returns_none_when_nothing_available(monkeypatch):
    monkeypatch.delenv("FRAMEWISE_FFMPEG_HWACCEL", raising=False)
    monkeypatch.setattr(K, "_available_hwaccels", lambda: ())
    assert K.detect_hwaccel() is None

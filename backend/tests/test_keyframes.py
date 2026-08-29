import shutil
import subprocess

import pytest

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


def test_parse_showinfo_pts_tolerates_scientific_notation():
    # Defensive: ffmpeg uses fixed-point, but if an exponent ever appears the
    # value must not be silently truncated to its mantissa.
    assert K.parse_showinfo_pts("x pts_time:1.5e2 y") == [150.0]


def test_select_passthrough_when_between_floor_and_cap():
    # 50 keyframes over 100s; floor = min(round(100/4), 30) = 25. 50 >= 25 and
    # 50 <= cap, so keyframe mode keeps every index (pass-through).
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


@pytest.fixture(autouse=True)
def _clear_hwaccel_cache():
    # Needed for integration tests that reach the REAL _available_hwaccels via
    # detect_hwaccel(); a no-op for the unit tests that monkeypatch it.
    clear = getattr(K._available_hwaccels, "cache_clear", None)
    if clear:
        clear()
    yield
    clear = getattr(K._available_hwaccels, "cache_clear", None)
    if clear:
        clear()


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


def _make_keyframe_clip(path, seconds=6, fps=10, gop=10):
    """A short H.264 clip with a forced keyframe every `gop` frames, so
    keyframe extraction is deterministic (keyframes at t = 0, gop/fps, ...)."""
    ff = shutil.which("ffmpeg")
    if ff is None:
        pytest.skip("ffmpeg not on PATH")
    subprocess.run(
        [ff, "-y", "-f", "lavfi", "-i",
         f"testsrc=duration={seconds}:size=320x240:rate={fps}",
         "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-g", str(gop), "-keyint_min", str(gop), "-sc_threshold", "0",
         str(path)],
        check=True, capture_output=True)
    return path


def test_extract_keyframe_jpegs_returns_paired_ts_and_bytes(tmp_path):
    clip = _make_keyframe_clip(tmp_path / "kf.mp4", seconds=6, fps=10, gop=10)
    out = K.extract_keyframe_jpegs(clip, width=320, hwaccel=None)
    # 6s @ 10fps, keyframe every 10 frames -> ~6 keyframes (allow EOF jitter).
    assert 5 <= len(out) <= 7
    ts = [t for t, _ in out]
    assert ts == sorted(ts)
    assert all(jpg.startswith(b"\xff\xd8") and jpg.endswith(b"\xff\xd9")
               for _, jpg in out)


def test_extract_keyframe_jpegs_software_fallback_on_hwaccel_failure(tmp_path, monkeypatch):
    clip = _make_keyframe_clip(tmp_path / "kf2.mp4", seconds=4, fps=10, gop=10)
    calls = []
    real_run = subprocess.run

    def fake_run(cmd, *a, **kw):
        calls.append(cmd)
        # First call carries a bogus hwaccel -> simulate ffmpeg failure.
        if "-hwaccel" in cmd:
            raise subprocess.CalledProcessError(1, cmd, b"", b"hwaccel boom")
        return real_run(cmd, *a, **kw)

    monkeypatch.setattr(K.subprocess, "run", fake_run)
    out = K.extract_keyframe_jpegs(clip, width=320, hwaccel="bogusaccel")
    assert len(out) >= 1                       # software retry produced frames
    assert any("-hwaccel" in c for c in calls)  # tried hwaccel first
    assert any("-hwaccel" not in c for c in calls)  # then software


def test_extract_keyframe_jpegs_frame_ceiling_in_command(tmp_path, monkeypatch):
    # The ceiling must bound ffmpeg's OUTPUT (`-frames:v`, an output option so
    # it must follow -i) — capping after the fact would still buffer the whole
    # decoded stream in stdout on all-intra footage.
    captured = {}

    class _R:
        stdout = b""
        stderr = b""

    def fake_run(cmd, *a, **kw):
        captured["cmd"] = cmd
        return _R()

    monkeypatch.setattr(K, "_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(K.subprocess, "run", fake_run)

    K.extract_keyframe_jpegs(tmp_path / "x.mp4", width=320, hwaccel=None,
                             frame_ceiling=123)
    cmd = captured["cmd"]
    assert cmd[cmd.index("-frames:v") + 1] == "123"
    assert cmd.index("-frames:v") > cmd.index("-i")

    K.extract_keyframe_jpegs(tmp_path / "x.mp4", width=320, hwaccel=None)
    assert "-frames:v" not in captured["cmd"]


def test_extract_keyframe_jpegs_ceiling_no_change_for_sparse_keyframes(tmp_path):
    # Normal GOP footage has far fewer keyframes than the ceiling, so a
    # bounded pass must return exactly what an unbounded pass returns.
    clip = _make_keyframe_clip(tmp_path / "kf3.mp4", seconds=6, fps=10, gop=10)
    unbounded = K.extract_keyframe_jpegs(clip, width=320, hwaccel=None)
    bounded = K.extract_keyframe_jpegs(clip, width=320, hwaccel=None,
                                       frame_ceiling=100)
    assert bounded == unbounded


def test_extract_keyframe_jpegs_ceiling_bounds_all_intra(tmp_path):
    # gop=1 -> every frame is a keyframe (the ProRes/screen-recording
    # pathological case where `-skip_frame nokey` skips nothing); the ceiling
    # must cap output at 10 frames instead of buffering all 60.
    clip = _make_keyframe_clip(tmp_path / "intra.mp4", seconds=6, fps=10, gop=1)
    out = K.extract_keyframe_jpegs(clip, width=320, hwaccel=None,
                                   frame_ceiling=10)
    assert len(out) == 10


def test_extract_keyframe_jpegs_pairs_to_shorter_on_count_mismatch(tmp_path, monkeypatch):
    # Defensive: if ffmpeg's stdout JPEG count and stderr pts count ever
    # diverge, pairing truncates to the shorter list without erroring.
    monkeypatch.setattr(K, "split_mjpeg_stream",
                        lambda buf: [b"\xff\xd8a\xff\xd9", b"\xff\xd8b\xff\xd9"])
    monkeypatch.setattr(K, "parse_showinfo_pts", lambda s: [0.0, 1.0, 2.0])

    class _R:
        stdout = b""
        stderr = b""
    monkeypatch.setattr(K.subprocess, "run", lambda *a, **kw: _R())
    out = K.extract_keyframe_jpegs(tmp_path / "x.mp4", width=320, hwaccel=None)
    assert out == [(0.0, b"\xff\xd8a\xff\xd9"), (1.0, b"\xff\xd8b\xff\xd9")]

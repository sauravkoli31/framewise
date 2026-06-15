import shutil
import subprocess

import pytest

from framewise.media.frames import sample_preview_frames, sample_detection_frames
from framewise.contracts.paths import is_valid_sha


def test_preview_frames_are_evenly_spaced(video_clip, data_dir):
    clip = video_clip("prev.mp4", seconds=4)
    frames = sample_preview_frames(clip, duration=4.0, n=5, data_dir=data_dir)
    assert len(frames) == 5
    ts = [t for t, _ in frames]
    assert ts == sorted(ts)
    assert all(0 <= t <= 4 for t in ts)
    assert all(is_valid_sha(sha) for _, sha in frames)


def test_detection_frames_capped_and_valid(video_clip, data_dir):
    clip = video_clip("det.mp4", seconds=4)
    frames = sample_detection_frames(clip, duration=4.0, fps_cap=0.5,
                                     data_dir=data_dir, max_frames=50)
    # Count is now keyframe-density-driven (a 4s testsrc clip has very few
    # I-frames), with the linear floor as a backstop; never 0, never huge.
    assert 1 <= len(frames) <= 50
    assert all(is_valid_sha(sha) for _, sha in frames)
    assert [t for t, _ in frames] == sorted(t for t, _ in frames)


def test_preview_frames_short_clip_near_eof(video_clip, data_dir):
    # regression: 15 frames over a 2s/10fps clip puts the late timestamps PAST
    # the last decodable frame; _grab must fall back to an earlier ts rather than
    # raise (which would fail SAMPLE_FRAMES and leave the video stuck at sampling).
    clip = video_clip("short.mp4", seconds=2)
    frames = sample_preview_frames(clip, duration=2.0, n=15, data_dir=data_dir)
    assert len(frames) == 15
    assert all(is_valid_sha(sha) for _, sha in frames)


def _keyframe_clip(path, seconds, fps=10, gop=10):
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


def test_detection_frames_keyframe_path_caps_and_spreads(tmp_path, data_dir):
    # 6s clip, keyframe every 1s -> ~6 keyframes. cap=4 thins by stride.
    clip = _keyframe_clip(tmp_path / "kf.mp4", seconds=6)
    frames = sample_detection_frames(clip, duration=6.0, data_dir=data_dir,
                                     max_frames=4)
    assert 1 <= len(frames) <= 4
    ts = [t for t, _ in frames]
    assert ts == sorted(ts)
    assert all(is_valid_sha(sha) for _, sha in frames)


def test_detection_frames_linear_fallback_for_sparse_keyframes(tmp_path, data_dir):
    # One keyframe over an 8s clip (giant GOP) -> below floor -> linear path.
    clip = _keyframe_clip(tmp_path / "sparse.mp4", seconds=8, gop=1000)
    frames = sample_detection_frames(clip, duration=8.0, data_dir=data_dir,
                                     fps_cap=0.5, max_frames=600)
    # floor = min(round(8/4)=2, 30) = 2; linear sampling gives at least floor.
    assert len(frames) >= 2
    ts = [t for t, _ in frames]
    assert ts == sorted(ts)
    # whole-duration coverage: a sampled ts lands in the back half (> 4s),
    # which the OLD first-1200s logic guaranteed only by accident.
    assert max(ts) > 4.0
    assert all(is_valid_sha(sha) for _, sha in frames)


def test_detection_frames_zero_duration_returns_empty(tmp_path, data_dir):
    # Guard returns before touching the file, so no real clip is needed.
    missing = tmp_path / "does-not-exist.mp4"
    assert sample_detection_frames(missing, duration=0.0, data_dir=data_dir) == []

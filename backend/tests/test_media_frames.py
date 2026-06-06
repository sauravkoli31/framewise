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
    # ~0.5 fps over 4s => up to ~2-8 frames depending on scene cuts; never 0, never huge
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

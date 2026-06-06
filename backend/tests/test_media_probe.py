from framewise.media.probe import probe, MediaMeta


def test_probe_reads_real_clip(video_clip):
    p = video_clip("probe.mp4", seconds=2)
    meta = probe(p)
    assert isinstance(meta, MediaMeta)
    assert meta.width == 320 and meta.height == 240
    assert meta.video_codec == "h264"
    assert meta.audio_codec == "aac"
    assert 1.5 <= meta.duration <= 2.6
    assert meta.size > 0
    assert meta.fps and 9 <= meta.fps <= 11
    assert "mp4" in (meta.container or "")
    assert meta.playable is True          # h264/aac/mp4

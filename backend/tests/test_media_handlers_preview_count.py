import framewise.media.handlers as handlers


def test_preview_frame_count_default():
    assert handlers.PREVIEW_FRAME_COUNT == 30

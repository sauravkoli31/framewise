import pytest
from framewise.contracts.playable import is_browser_playable


@pytest.mark.parametrize("container,vcodec,acodec,expected", [
    ("mov,mp4,m4a", "h264", "aac", True),
    ("matroska,webm", "vp9", "opus", True),       # webm
    ("matroska,webm", "hevc", "aac", False),       # mkv/hevc
    ("mov,mp4,m4a", "hevc", "aac", False),         # hevc in mp4 -> no
    ("avi", "mpeg4", "mp3", False),
    ("mov", "prores", "aac", False),               # mov alone rejected when codec not browser-playable
])
def test_truth_table(container, vcodec, acodec, expected):
    assert is_browser_playable(container, vcodec, acodec) is expected


def test_none_inputs_are_not_playable():
    assert is_browser_playable(None, None, None) is False

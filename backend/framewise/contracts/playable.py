# Single source of truth for browser playability. Frontend never reimplements.
_PLAYABLE_VCODECS = {"h264", "avc1", "vp8", "vp9", "av1"}
_PLAYABLE_ACODECS = {"aac", "mp3", "opus", "vorbis", None, ""}
_PLAYABLE_CONTAINER_TOKENS = {"mp4", "m4a", "mov", "webm"}


def _container_ok(container: str) -> bool:
    tokens = {t.strip().lower() for t in (container or "").replace(",", " ").split()}
    return bool(tokens & _PLAYABLE_CONTAINER_TOKENS)


def is_browser_playable(container: str | None, vcodec: str | None,
                        acodec: str | None) -> bool:
    if not _container_ok(container or ""):
        return False
    if (vcodec or "").lower() not in _PLAYABLE_VCODECS:
        return False
    if (acodec or "").lower() not in _PLAYABLE_ACODECS:
        return False
    return True

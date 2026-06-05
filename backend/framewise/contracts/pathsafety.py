import os
from pathlib import Path


class PathSafetyError(Exception):
    pass


def resolve_under_roots(candidate: str, roots: list[Path]) -> Path:
    """Resolve candidate and assert it is a non-symlink file under an allowlisted
    realpath root. Raises PathSafetyError on any violation."""
    if not roots:
        raise PathSafetyError("no source roots configured")
    real = Path(os.path.realpath(candidate))
    for root in roots:
        rroot = root.resolve()
        if real == rroot or rroot in real.parents:
            # final-component symlink guard
            if os.path.islink(candidate):
                raise PathSafetyError("symlink not allowed")
            return real
    raise PathSafetyError("path escapes allowlisted roots")

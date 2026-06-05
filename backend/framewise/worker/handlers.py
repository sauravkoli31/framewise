from framewise.worker.registry import register
from framewise.contracts.enums import JobType


@register(JobType.NOOP)
def _noop(payload: dict, ctx: dict) -> None:  # noqa: ARG001
    """Production NOOP handler — does nothing, just completes successfully."""
    return None

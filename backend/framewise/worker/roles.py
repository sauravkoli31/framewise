from typing import Literal

from framewise.contracts.enums import JobType

WorkerRole = Literal["all", "general", "detect"]


def filters_for_role(
    role: WorkerRole,
) -> tuple[set[JobType] | None, set[JobType] | None]:
    """Return the queue include/exclude filters for a worker role."""
    if role == "general":
        return None, {JobType.DETECT_FACES}
    if role == "detect":
        return {JobType.DETECT_FACES}, None
    return None, None

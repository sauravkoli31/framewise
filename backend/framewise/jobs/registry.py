from typing import Callable
from framewise.contracts.enums import JobType

Handler = Callable[[dict, dict], None]
HANDLERS: dict[JobType, Handler] = {}


def register(job_type: JobType):
    def deco(fn: Handler) -> Handler:
        HANDLERS[job_type] = fn
        return fn
    return deco

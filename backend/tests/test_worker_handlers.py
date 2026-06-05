"""Verify the production NOOP handler is registered when the module is imported."""
import importlib
from framewise.contracts.enums import JobType
from framewise.worker.registry import HANDLERS
import framewise.worker.handlers as _handlers_mod


def test_noop_handler_registered():
    # Re-import (reload) to ensure registration runs even if a prior test popped it.
    importlib.reload(_handlers_mod)
    assert JobType.NOOP in HANDLERS, (
        "Production NOOP handler must be registered in HANDLERS after importing "
        "framewise.worker.handlers"
    )

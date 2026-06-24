"""Pure transition-table tests for the source_ops state engine (§P1.1).

`next_state(state, event)` is a pure function: every legal (state, event) pair
returns the documented next state; every illegal pair returns None.
"""
import pytest

from framewise.sources.source_ops import SourceEvent, SourceState, next_state

S = SourceState
E = SourceEvent

# The exact §P1.1 transition table — the single source of truth for legal moves.
LEGAL = [
    (S.IDLE, E.REBUILD, S.REBUILD_PURGING),
    (S.IDLE, E.SCAN, S.SCANNING),
    (S.IDLE, E.DELETE, S.DELETING),
    # UNAVAILABLE is a non-busy parking state: a rescan recovers it, a delete may
    # proceed, and a rebuild can re-claim it (C3).
    (S.UNAVAILABLE, E.REBUILD, S.REBUILD_PURGING),
    (S.UNAVAILABLE, E.SCAN, S.SCANNING),
    (S.UNAVAILABLE, E.DELETE, S.DELETING),
    (S.REBUILD_PURGING, E.PURGE_PROGRESS, S.REBUILD_PURGING),
    (S.REBUILD_PURGING, E.PURGE_DONE, S.REBUILD_RESCANNING),
    (S.REBUILD_RESCANNING, E.VIDEOS_READY, S.IDLE),
    (S.SCANNING, E.RELEASE, S.IDLE),
    (S.DELETING, E.RELEASE, S.IDLE),
]


@pytest.mark.parametrize("state,event,expected", LEGAL,
                         ids=[f"{s.value}+{e.value}" for s, e, _ in LEGAL])
def test_legal_transitions(state, event, expected):
    assert next_state(state, event) == expected


# Every (state, event) pair NOT in the legal table must be illegal (-> None).
_LEGAL_PAIRS = {(s, e) for s, e, _ in LEGAL}
_ALL_PAIRS = [(s, e) for s in SourceState for e in SourceEvent]
ILLEGAL = [(s, e) for (s, e) in _ALL_PAIRS if (s, e) not in _LEGAL_PAIRS]


@pytest.mark.parametrize("state,event", ILLEGAL,
                         ids=[f"{s.value}+{e.value}" for s, e in ILLEGAL])
def test_illegal_transitions_return_none(state, event):
    assert next_state(state, event) is None


def test_named_illegal_examples():
    # Spelled-out cases from the plan so a regression is obvious in the report.
    assert next_state(S.REBUILD_PURGING, E.SCAN) is None
    assert next_state(S.SCANNING, E.PURGE_DONE) is None
    assert next_state(S.IDLE, E.RELEASE) is None
    assert next_state(S.REBUILD_RESCANNING, E.REBUILD) is None


def test_enum_values_are_the_status_strings():
    # The flat status enum values are the literal status strings stored on the row.
    assert SourceState.IDLE.value == "idle"
    assert SourceState.SCANNING.value == "scanning"
    assert SourceState.DELETING.value == "deleting"
    assert SourceState.REBUILD_PURGING.value == "rebuild_purging"
    assert SourceState.REBUILD_RESCANNING.value == "rebuild_rescanning"
    # The offline-mount parking state is now a first-class status (C3).
    assert SourceState.UNAVAILABLE.value == "unavailable"
    # str-Enum: the value compares equal to the bare string (DB round-trips).
    assert SourceState.IDLE == "idle"

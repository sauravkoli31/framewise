"""Helpers for distinguishing user-confirmed people from provisional ones.

Clustering (`recluster`) creates a provisional `Person` per group so that
cross-video unification (`assign_online` + `auto_merge_persons`) has something
to attach faces to. Those provisional persons are internal plumbing — they must
NOT surface as named people in the UI. A person becomes user-confirmed only when
the user names/merges/bulk-assigns it, at which point its faces are LOCKED
(see `faces/review.py`). So "has >=1 locked, non-ignored face" is the single,
reliable signal for a confirmed person, and every user-facing people listing
filters on it.
"""
from sqlalchemy import select

from framewise.db.models import Face


def confirmed_person_ids_subq():
    """A scalar subquery of person ids the user has confirmed (named/merged) —
    i.e. persons with at least one locked, non-ignored face. Provisional persons
    auto-created by `recluster` have no locked faces and are excluded."""
    return (
        select(Face.person_id)
        .where(Face.locked == True,  # noqa: E712
               Face.person_id.is_not(None),
               Face.ignored == False)  # noqa: E712
        .distinct()
    )

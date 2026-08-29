"""PostgreSQL SQL fragments for probing a job's JSON ``payload``.

``jobs.payload`` remains a JSON text column because job payloads are heterogeneous.
These helpers cast it to ``jsonb`` and extract integer identifiers consistently.

``key`` is always a code-level constant (never user input), so interpolating it into
the fragment is safe. Id *operands* stay bound parameters or inlined-as-ints at the
call sites — this module never interpolates a value.
"""


def payload_int_expr(key: str) -> str:
    """Return SQL extracting ``payload -> key`` as an integer."""
    return f"CAST(payload::jsonb ->> '{key}' AS INTEGER)"


def payload_int_match(key: str, rhs_sql: str) -> str:
    """Guarded predicate matching ``payload -> key`` (as int) against ``rhs_sql``.

    ``rhs_sql`` is the comparison tail the caller composes — e.g. ``"= :sid"`` for a
    bound scalar or ``"IN (1, 2, 3)"`` for an inlined int list. The
    ``payload IS NOT NULL`` / value-not-null guards make the predicate total: a NULL
    or key-less payload is simply non-matching. That guard is a no-op for the result
    (``= ``/``IN`` on a NULL operand is already non-matching), so adding it to the
    equality call sites that historically omitted it never drops a valid row — it
    just states the intent and matches the strictest existing copy. Returns e.g.::

        payload IS NOT NULL AND (<expr>) IS NOT NULL AND (<expr>) = :sid
    """
    expr = payload_int_expr(key)
    return f"payload IS NOT NULL AND ({expr}) IS NOT NULL AND ({expr}) {rhs_sql}"

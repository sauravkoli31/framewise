"""Dual-DB SQL fragments for probing a job's JSON ``payload`` (issue #35).

``jobs.payload`` is a JSON *text* column (no FK), so pulling a scalar id out of it
needs a dialect-specific accessor: Postgres casts ``payload`` to ``jsonb``, reads the
key with ``->>`` (which yields text) and ``CAST(... AS INTEGER)``; SQLite (and the
test backend) uses ``json_extract``. This module is the ONE place that dialect fork
lives — every caller (queue coalescing, source purge, ML-park probe) composes its
predicate through here, so the branch can never silently drift across modules again.

``key`` is always a code-level constant (never user input), so interpolating it into
the fragment is safe. Id *operands* stay bound parameters or inlined-as-ints at the
call sites — this module never interpolates a value.
"""


def payload_int_expr(dialect_name: str, key: str) -> str:
    """SQL fragment extracting ``payload -> key`` as an integer for ``dialect_name``.

    ``"postgresql"`` → ``CAST(payload::jsonb ->> 'key' AS INTEGER)``; any other
    dialect (SQLite / the test backend) → ``json_extract(payload, '$.key')``.
    """
    if dialect_name == "postgresql":
        return f"CAST(payload::jsonb ->> '{key}' AS INTEGER)"
    return f"json_extract(payload, '$.{key}')"


def payload_int_match(dialect_name: str, key: str, rhs_sql: str) -> str:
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
    expr = payload_int_expr(dialect_name, key)
    return f"payload IS NOT NULL AND ({expr}) IS NOT NULL AND ({expr}) {rhs_sql}"

"""Unit tests for the dual-DB payload-extraction helpers (issue #35).

These pin the exact SQL fragment each dialect branch emits so the extraction logic
— now living in exactly one place — cannot silently drift again.
"""
from framewise.jobs.sql import payload_int_expr, payload_int_match


def test_payload_int_expr_postgresql():
    assert (payload_int_expr("postgresql", "video_id")
            == "CAST(payload::jsonb ->> 'video_id' AS INTEGER)")


def test_payload_int_expr_sqlite():
    assert (payload_int_expr("sqlite", "source_id")
            == "json_extract(payload, '$.source_id')")


def test_payload_int_expr_unknown_dialect_falls_back_to_sqlite_form():
    # Any non-postgres dialect (incl. the test backend) uses json_extract.
    assert (payload_int_expr("mysql", "video_id")
            == "json_extract(payload, '$.video_id')")


def test_payload_int_match_postgresql_equality():
    assert (payload_int_match("postgresql", "source_id", "= :sid")
            == "payload IS NOT NULL AND (CAST(payload::jsonb ->> 'source_id' AS "
               "INTEGER)) IS NOT NULL AND (CAST(payload::jsonb ->> 'source_id' AS "
               "INTEGER)) = :sid")


def test_payload_int_match_sqlite_in_list():
    assert (payload_int_match("sqlite", "video_id", "IN (1, 2, 3)")
            == "payload IS NOT NULL AND (json_extract(payload, '$.video_id')) IS NOT "
               "NULL AND (json_extract(payload, '$.video_id')) IN (1, 2, 3)")

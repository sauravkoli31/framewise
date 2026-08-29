"""Unit tests for PostgreSQL job-payload extraction helpers."""
from framewise.jobs.sql import payload_int_expr, payload_int_match


def test_payload_int_expr():
    assert (payload_int_expr("video_id")
            == "CAST(payload::jsonb ->> 'video_id' AS INTEGER)")


def test_payload_int_match_equality():
    assert (payload_int_match("source_id", "= :sid")
            == "payload IS NOT NULL AND (CAST(payload::jsonb ->> 'source_id' AS "
               "INTEGER)) IS NOT NULL AND (CAST(payload::jsonb ->> 'source_id' AS "
               "INTEGER)) = :sid")

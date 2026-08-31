import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import framewise.system.storage as storage


SNAPSHOT = {
    "storage": {
        "total_bytes": 30,
        "data_directory_bytes": 10,
        "database_bytes": 20,
        "categories": {"other": 10},
    },
    "library": {"videos": {"active": 3}},
    "jobs": {"queued": 2},
}


class StorageSnapshotCacheTests(unittest.TestCase):
    def test_slow_refresh_returns_immediately_and_is_coalesced(self):
        """Catches request threads waiting for, or duplicating, a slow measurement."""
        cache_type = getattr(storage, "StorageSnapshotCache", None)
        self.assertIsNotNone(cache_type, "StorageSnapshotCache must be implemented")

        with TemporaryDirectory() as directory:
            cache = cache_type(Path(directory), max_age_seconds=3_600)
            started = threading.Event()
            release = threading.Event()
            calls = 0

            def measure():
                nonlocal calls
                calls += 1
                started.set()
                release.wait(timeout=2)
                return SNAPSHOT

            before = time.monotonic()
            first = cache.get(measure)
            elapsed = time.monotonic() - before
            second = cache.get(measure)

            self.assertLess(elapsed, 0.25)
            self.assertEqual(first["status"], "refreshing")
            self.assertIsNone(first["refreshed_at"])
            self.assertIsNone(first["snapshot"])
            self.assertEqual(second["status"], "refreshing")
            self.assertTrue(started.wait(timeout=1))
            self.assertEqual(calls, 1)

            release.set()
            deadline = time.monotonic() + 2
            result = cache.get(measure)
            while result["status"] != "ready" and time.monotonic() < deadline:
                time.sleep(0.01)
                result = cache.get(measure)

            self.assertEqual(result["status"], "ready")
            self.assertIsNotNone(result["refreshed_at"])
            self.assertEqual(result["snapshot"], SNAPSHOT)
            self.assertEqual(calls, 1)

    def test_persisted_snapshot_is_available_without_waiting_after_restart(self):
        """Catches an application restart throwing away the expensive measurement."""
        cache_type = getattr(storage, "StorageSnapshotCache", None)
        self.assertIsNotNone(cache_type, "StorageSnapshotCache must be implemented")

        with TemporaryDirectory() as directory:
            data_dir = Path(directory)
            first_cache = cache_type(data_dir, max_age_seconds=3_600)
            measured = threading.Event()

            def measure():
                measured.set()
                return SNAPSHOT

            first_cache.get(measure)
            self.assertTrue(measured.wait(timeout=1))
            deadline = time.monotonic() + 2
            result = first_cache.get(measure)
            while result["status"] != "ready" and time.monotonic() < deadline:
                time.sleep(0.01)
                result = first_cache.get(measure)
            self.assertEqual(result["status"], "ready")

            restarted_cache = cache_type(data_dir, max_age_seconds=3_600)
            before = time.monotonic()
            restored = restarted_cache.get(
                lambda: self.fail("a fresh persisted snapshot must not be remeasured")
            )

            self.assertLess(time.monotonic() - before, 0.1)
            self.assertEqual(restored["status"], "ready")
            self.assertEqual(restored["snapshot"], SNAPSHOT)


if __name__ == "__main__":
    unittest.main()

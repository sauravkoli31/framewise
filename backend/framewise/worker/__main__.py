import os

from framewise.worker.launcher import run


def main() -> None:
    run(int(os.environ.get("FRAMEWISE_WORKER_CONCURRENCY", "1")))


if __name__ == "__main__":
    main()

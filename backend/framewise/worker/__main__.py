from framewise.config import get_settings
from framewise.worker.launcher import run


def main() -> None:
    run(get_settings().worker_concurrency)


if __name__ == "__main__":
    main()

import socket
from framewise.config import get_settings
from framewise.db.session import make_engine
from framewise.worker.loop import run_forever
from framewise.worker import handlers  # noqa: F401 (registers NOOP handler)
from framewise.media import handlers as media_handlers  # noqa: F401 (registers media pipeline)
from framewise.faces import handlers as faces_handlers  # noqa: F401 (registers DETECT_FACES)


def main() -> None:
    s = get_settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    engine = make_engine(f"sqlite:///{s.data_dir}/framewise.db")
    run_forever(engine, worker_id=f"worker-{socket.gethostname()}")


if __name__ == "__main__":
    main()

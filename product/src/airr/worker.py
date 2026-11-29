"""Worker lifecycle with independent liveness and external-claim reconciliation sweep."""

import argparse
import logging
import signal
import threading
import time

from .config import Settings
from .db import make_engine, make_session_factory
from .modules.classification.budget import sweep_stale_reservations
from .modules.classification.worker import process_classification_once
from .modules.delivery.sweeper import sweep_expired
from .modules.delivery.worker import process_delivery_once
from .modules.health.heartbeat import Heartbeat

__all__ = ["process_classification_once", "process_delivery_once"]


def main():
    parser = argparse.ArgumentParser(description="AIRR background worker")
    parser.add_argument("kind", choices=["classify", "deliver"])
    parser.add_argument("--daemon", action="store_true")
    parser.add_argument("--interval", type=float, default=1.5)
    args = parser.parse_args()
    settings = Settings.from_env()
    engine = make_engine(settings.db_url)
    sf = make_session_factory(engine)
    operation = process_classification_once if args.kind == "classify" else process_delivery_once
    stopping = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stopping.set())
    try:
        with Heartbeat(sf, "classifier" if args.kind == "classify" else "delivery"):
            sweep_at = 0
            while not stopping.is_set():
                try:
                    if args.kind == "deliver" and time.monotonic() >= sweep_at:
                        sweep_expired(sf)
                        sweep_at = time.monotonic() + 15
                    elif args.kind == "classify" and time.monotonic() >= sweep_at:
                        sweep_stale_reservations(sf)
                        sweep_at = time.monotonic() + 15
                    processed = operation(sf, settings=settings)
                    if not args.daemon:
                        return
                    if not processed:
                        stopping.wait(max(0.25, args.interval))
                except Exception:
                    logging.getLogger("airr.worker").error("WORKER_OPERATION_FAILED")
                    if not args.daemon:
                        raise
                    stopping.wait(max(1, args.interval))
    finally:
        stopping.set()
        engine.dispose()


if __name__ == "__main__":
    main()

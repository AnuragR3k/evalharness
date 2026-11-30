"""CLI entry point. Lazy imports keep `api` and `worker` independently runnable."""

from __future__ import annotations

import argparse
import asyncio

from .config import get_settings
from .logging import configure_logging


def main() -> None:
    settings = get_settings()
    parser = argparse.ArgumentParser(prog="evalharness")
    sub = parser.add_subparsers(dest="command", required=True)

    api_cmd = sub.add_parser("api", help="run the HTTP API + dashboard")
    api_cmd.add_argument("--host", default=settings.host)
    api_cmd.add_argument("--port", type=int, default=settings.port)

    worker_cmd = sub.add_parser("worker", help="consume queued evaluation runs")
    worker_cmd.add_argument("--once", action="store_true", help="process one pending run then exit")

    args = parser.parse_args()
    configure_logging(settings.log_level)

    if args.command == "api":
        import uvicorn

        from .api.app import create_app  # supplied by SA1

        uvicorn.run(create_app(), host=args.host, port=args.port, log_level="warning")
    else:
        from .evals.worker import run_worker  # supplied by SA2

        asyncio.run(run_worker(once=args.once))


if __name__ == "__main__":
    main()

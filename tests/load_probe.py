"""Lightweight concurrency probe for a running evalharness API.

Not a pytest test (the filename deliberately does not start with ``test_``).
Run it against a live server:

    .venv/bin/python tests/load_probe.py --n 20 --url http://127.0.0.1:8000 \
        --dataset-id 1 --agent-id 1 --token dev-token

It hits ``GET /health`` once, then fires ``N`` ``POST /runs`` requests
concurrently and reports p50/p95 latencies plus a status-code histogram.
"""

from __future__ import annotations

import argparse
import asyncio
import math
import time
from collections import Counter

import httpx


def percentile(values: list[float], fraction: float) -> float:
    """Linearly interpolated percentile (0..1) of a list of latencies in ms."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * min(max(fraction, 0.0), 1.0)
    lower, upper = math.floor(rank), math.ceil(rank)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] * (upper - rank) + ordered[upper] * (rank - lower)


async def _timed(
    client: httpx.AsyncClient, method: str, url: str, **kwargs: object
) -> tuple[float, int]:
    started = time.perf_counter()
    response = await client.request(method, url, **kwargs)
    return (time.perf_counter() - started) * 1000.0, response.status_code


async def probe(args: argparse.Namespace) -> None:
    headers = {"Authorization": f"Bearer {args.token}"} if args.token else {}
    async with httpx.AsyncClient(base_url=args.url, timeout=args.timeout) as client:
        health_ms, health_status = await _timed(client, "GET", "/health")
        print(f"health: HTTP {health_status} in {health_ms:.1f} ms")

        payload = {
            "dataset_id": args.dataset_id,
            "agent_id": args.agent_id,
            "repetitions": args.repetitions,
            "concurrency": args.concurrency,
            "judge_model": "mock",
            "pass_threshold": 80.0,
            "timeout_ms": 15000,
        }

        async def one() -> tuple[float, int]:
            return await _timed(client, "POST", "/runs", headers=headers, json=payload)

        results = await asyncio.gather(*(one() for _ in range(args.n)))
        latencies = [item[0] for item in results]
        statuses = Counter(item[1] for item in results)

    print(f"POST /runs x{args.n}: status histogram {dict(sorted(statuses.items()))}")
    print(f"p50: {percentile(latencies, 0.50):.1f} ms")
    print(f"p95: {percentile(latencies, 0.95):.1f} ms")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--n", type=int, default=10, help="concurrent POST /runs requests")
    parser.add_argument("--dataset-id", type=int, default=1)
    parser.add_argument("--agent-id", type=int, default=1)
    parser.add_argument("--token", default="dev-token")
    parser.add_argument("--repetitions", type=int, default=1)
    parser.add_argument("--concurrency", type=int, default=1)
    parser.add_argument("--timeout", type=float, default=10.0, help="per-request timeout (s)")
    args = parser.parse_args()
    if args.n < 1:
        parser.error("--n must be at least 1")
    asyncio.run(probe(args))


if __name__ == "__main__":
    main()

"""Sample Lambda for CloudPulse to monitor: a tiny order processor.

Standard library only. Each invocation writes one structured log line and one CloudWatch
Embedded Metric Format (EMF) line. CloudPulse reads the function's standard AWS/Lambda
metrics and its logs; the custom EMF metrics are visible in CloudWatch only.

Run locally:  python examples/demo-workload/handler.py --count 20 --failure-rate 0.2
"""

from __future__ import annotations

import argparse
import json
import random
import time
from typing import Any

NAMESPACE = "CloudPulse/DemoWorkload"


class OrderRejectedError(Exception):
    """Raised for orders that ask to fail, so Lambda records a real error."""


def emf(duration_ms: float, failed: bool) -> dict[str, Any]:
    return {
        "_aws": {
            "Timestamp": int(time.time() * 1000),
            "CloudWatchMetrics": [
                {
                    "Namespace": NAMESPACE,
                    "Dimensions": [["Service"]],
                    "Metrics": [
                        {"Name": "OrdersProcessed", "Unit": "Count"},
                        {"Name": "OrdersFailed", "Unit": "Count"},
                        {"Name": "ProcessingTime", "Unit": "Milliseconds"},
                    ],
                }
            ],
        },
        "Service": "demo-orders",
        "OrdersProcessed": 0 if failed else 1,
        "OrdersFailed": 1 if failed else 0,
        "ProcessingTime": round(duration_ms, 2),
    }


def lambda_handler(event: dict[str, Any], context: object = None) -> dict[str, Any]:
    """Event: ``{"order_id": str, "delay_ms": number, "fail": bool}`` (all optional)."""
    started = time.perf_counter()
    order_id = str(event.get("order_id", "unknown"))
    time.sleep(min(float(event.get("delay_ms", 0)), 5000) / 1000)
    failed = bool(event.get("fail", False))
    duration_ms = (time.perf_counter() - started) * 1000
    message = "order processing failed" if failed else "order processed"
    level = "ERROR" if failed else "INFO"
    print(json.dumps({"level": level, "message": message, "order_id": order_id}))
    print(json.dumps(emf(duration_ms, failed)))
    if failed:
        raise OrderRejectedError(order_id)
    return {"order_id": order_id, "status": "processed"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--failure-rate", type=float, default=0.1)
    args = parser.parse_args()
    for number in range(args.count):
        event = {
            "order_id": f"order-{number}",
            "delay_ms": random.uniform(5, 60),  # noqa: S311 - not security related
            "fail": random.random() < args.failure_rate,  # noqa: S311
        }
        try:
            lambda_handler(event)
        except OrderRejectedError:
            continue


if __name__ == "__main__":
    main()

"""Does the shop work? One order through the front door, followed until the saga ends (as chaos-check.sh does)."""

from __future__ import annotations

import json
import random
import time
import urllib.error
import urllib.request
from collections.abc import Callable

TIMEOUT = 10  # seconds per HTTP call


def order_once(base_url: str, sleep: Callable[[float], None] = time.sleep) -> str:
    """Places one order (SKU-7: 600 in stock, helm test counts SKU-6) and returns its final status, CONFIRMED or
    CANCELLED, or what went wrong. The saga ends within ~35 s (its timeout is 30 s), so 40 s are waited at most."""
    body = json.dumps({"customerId": "chaos-run", "items": [{"sku": "SKU-7", "qty": 1}]}).encode()
    request = urllib.request.Request(
        f"{base_url}/api/orders",
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            # a new key each attempt: never a replay of an earlier order
            "Idempotency-Key": f"chaos-run-{time.time_ns()}-{random.randrange(10**6)}",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as answer:  # noqa: S310 (our own shop)
            order_id = json.load(answer)["orderId"]
    except urllib.error.HTTPError as e:
        return f"not placed (HTTP {e.code})"
    except (OSError, ValueError, KeyError) as e:
        return f"not placed ({type(e).__name__})"
    status = ""
    for _ in range(40):
        try:
            with urllib.request.urlopen(f"{base_url}/api/orders/{order_id}", timeout=TIMEOUT) as answer:  # noqa: S310
                status = json.load(answer).get("status", "")
        except (OSError, ValueError):
            status = ""
        if status in ("CONFIRMED", "CANCELLED"):
            return status
        sleep(1)
    return f"still {status or 'unknown'} after 40 s"

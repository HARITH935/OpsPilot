# ADR 0017 — The gateway retries a request that never reached the service, POST included

- **Status:** Accepted
- **Date:** 2026-12-08
- **Changes:** Part B §B2.4, "retry 3× exponential backoff + jitter (idempotent calls only)"

## Context
The gateway retries GET and HEAD when a service can't be reached or answers 502 / 503 (step 2.11a). Every other
method is never retried, because a second POST /api/orders could create a second order.

The CI load test (step 4.7a, since step 6.1b with the observability stack running beside it) then lost **one request
of ~13,900** in 2 of 6 runs while the HPA was starting pods (known gap 11). One of them, on PR #63:

- 16:37:20–21: the HPA started two new order-service pods. Two JVMs starting take most of the node's CPU.
- 16:37:24: `POST /api/orders failed (HttpConnectTimeoutException): HTTP connect timed out` — the *existing* order
  pod didn't accept the TCP connection within the gateway's 1 s connect timeout. The customer got 503.

The order service never saw that request: with HTTP/1.1, the request (line, headers, body) is only written once the
TCP connection is open. A connection that was refused or never accepted means **nothing was sent**.

## Decision
For every method other than GET / HEAD, the gateway retries **only when the request never reached the service**:
the connection was refused (`ConnectException`) or not accepted in time (`HttpConnectTimeoutException`). Same attempts
and waits as the GET retry (3 retries, 100 / 200 / 400 ms ± 50%), and every attempt still passes the route's circuit
breaker. Never retried for these methods:

- **any answer**, even 502 / 503: the service may have done part of the work before answering;
- **a timeout after connecting** (504): the request was sent, the order may exist.

GET / HEAD keep their rules unchanged. In code: `RouteResilience` uses a second retry per route, named
`<route>-unsent` (so its metrics are separate: `resilience4j_retry_calls_total{name="orders-unsent"}`), with
`GatewayExceptionHandler.neverConnected` as its only reason to retry.

## Consequences
- A customer's order survives a moment in which a pod doesn't accept connections (CPU starvation, a pod just
  removed from the Service but still listed, a restart) instead of failing with 503.
- A POST to a service that is really down now takes the retries' waits (~0.7 s) before its 503, like a GET always did.
- Proven by `UnsentRequestRetryTest`: the order service only starts listening at the first retry, and receives exactly
  one POST with its body complete (the body is not used up by the refused attempt). Unit tests pin down what is *not*
  retried: a 503 answer, a timeout after connecting.
- Belt and braces: `POST /api/orders` also supports an `Idempotency-Key` (step 1.4b), so a client that sends one is
  safe from duplicates even in cases this rule doesn't cover.
- Whether the CI load test's single failures stop is only visible over several runs once a new gateway image is
  deployed (image-tag bump): this ADR fixes the one cause that was seen, not every possible one.

## Alternatives considered
- **Retry every POST on 503 / connect errors** — rejected: a 503 can come after work was done.
- **A longer connect timeout** — rejected: hides a starved pod for longer and slows down every real outage.
- **Loosen the load test (allow a few 5xx)** — rejected: it would hide real failures.

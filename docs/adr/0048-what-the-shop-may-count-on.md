# ADR 0048 — What the shop's website may count on, and a bad release of its own

- **Status:** Accepted (Harith, 2027-01-01: yes to what the audit of the backend suggested)
- **Date:** 2027-01-01
- **Builds on:** [ADR 0042](0042-deskbasket.md) (DeskBasket and its live mode), [ADR 0017](0017-retry-requests-that-never-arrived.md)
  (what the gateway repeats), [ADR 0018](0018-phase7-foundations.md) (the chaos flags)
- **Changes:** the answers of all four services, a new shared module (`common-web`), a release switch in order-service, the
  Docker Compose stack, a `Makefile`

## Context
DeskBasket was built against a **contract**: what it may ask the backend, and what comes back. The public demo only pretends,
so nobody had tried that contract on the real services, which are older. An audit on 27 December compared the two. A
customer would have noticed three differences: the products came as SKU-1, SKU-10, SKU-2; a mistyped order number was
answered with "your request is broken" instead of "not found"; and an order was confirmed before the page could show its
steps. Programs were missing more: no number to find a request by, no fixed word for an error, and without its database
the shop was "too slow" instead of "not right now".

The demo's story was missing too. A new version goes out, orders fail, it is taken back: on the real shop that could not be
played outside the chaos lab.

## Decision
1. **Every answer names its request and its version.** The gateway gives each request a number (a UUID, never the client's
   own text), tells the service, and both write it in their logs. `X-Request-Id` and `X-Service-Version` are on every answer.
2. **Errors stay `ProblemDetail`** (RFC 9457) and get two more fields: `code`, a fixed word for programs, and `requestId`.
   The contract had its own error format. But the services, the Command Center and the tests already speak the standard one,
   and the shop decides by the status anyway.
3. **An order that makes no sense is refused** (400): half a product, the same product on two lines, more than 64 KB. The
   customer id must be a made-up one: a name or an e-mail address doesn't fit. **It is never returned**, and the log shows its
   first 8 characters. There is no login, so whoever has an order's number can read that order.
4. **No database: 503 and "try again in 2 s"**, after 1.5 s of waiting for a connection. The gateway gives up after 2 s, so a
   longer wait would reach the customer as "too slow". An answer that says when to come back is not repeated by the gateway.
5. **A service that is told to stop finishes its running requests first**, for up to 8 s. Docker kills after 10. **One that is
   killed goes on with its orders after the restart.** Kafka hands a silent reader's messages to the next one after 10 s,
   not after its default of 45: an order has only 30. The price: a service that hangs for longer than 10 s counts as dead
   too, and some messages are read twice. The duplicate check is made for that.
6. **`RELEASE=v2-bad` is a bad release of order-service.** 3 in 10 requests to `/api/orders` fail with 500, reading an order
   too. They fail before anything is read or saved: no order exists that the customer wasn't told about, and the
   Idempotency-Key stays free for the next try. The release's name is in every answer, log line and metric.
   - **Both releases are the same image; a setting tells them apart** (a *feature flag*). Two images would differ in one
     `if` and need a second build.
   - **Only the command line switches it:** `make bad-release` and `make rollback` start the container again with the other
     setting. No address does, and a test tries the likely ones.
   - **The chaos flag of scenario C05 stays beside it**, with its own error and log text. The detector and the AI were
     measured with it.
7. **The gateway's circuit breaker stays.** When half of the last 20 requests failed, it refuses order requests for 30 s. At
   3 in 10 that happens now and then, so during a bad release a customer sees a 500 or a 503. To the shop both mean the
   same: no order was made, and trying again is safe.
8. **In Docker Compose an order takes about 3 s:** reserving 1 s, paying 1.5 s. Counted from the event that starts the step,
   so a hundred orders wait side by side and not in a queue. **Kubernetes has no such wait:** the chaos lab, the detector's
   training data and the benchmark go on seeing the services as they were.
9. **Short commands:** `make up`, `down`, `reset`, `bad-release`, `rollback`, `fault-status`, `test`; `make` alone lists them
   all. They only run what the guides already say, and print it.

## Where the contract gave way
| The contract | The services | Why they keep it |
|---|---|---|
| Pages from 1, `items` and `total` | Pages from 0, `content` and `totalElements` | Everything here speaks it; the website translates in one function |
| 409 for a key that belongs to another order; a repeated order is always `PENDING` | 422; the order's real status | 422 is what the draft standard for this header says; the website only reads the order number |
| Keys are forgotten after a day | Kept with the order | A key is part of the order's row; nothing has to be cleaned up |
| 20 requests a second, 40 at once | 10 a second without a login, 20 with one | A protection nobody asked to loosen; the website asks once a second |
| HTTP calls between the services, one database, cents | Kafka events, a database each, `NUMERIC` | The same guarantees, already tested |
| JSON logs everywhere | JSON on Kubernetes and with the observability file, plain text otherwise | A person reads the plain ones |

## Consequences
- **Not on the cluster yet.** The Helm chart names a fixed image, so the chaos lab and the Codespace go on with the services
  from before. The next time that image is raised, the lab has to be run with it: there is a new label (`release`) on
  order-service's metrics.
- **The benchmark isn't touched.** It runs from its own frozen branches.
- **Found by the tests on GitHub:** the test of the killed service passed, but took 46 s. The service was back long before
  Kafka gave it its messages, so the order can only have ended as "cancelled, took too long", and the test accepted that.
  The 10 s in decision 5 come from there. The test now demands that the order is confirmed.
- **Everybody's orders are slower in Docker Compose**, on purpose. `RESERVE_DELAY_MS=0 PAYMENT_DELAY_MS=0` gives the old speed.
- `make up` after `make bad-release` brings the good release back: the release is a setting of one start.

## Not chosen
- **An admin page or address for the bad release.** Anyone who finds it could break the shop.
- **A plain `sleep` before each step.** One consumer handles one message after the other: the thirtieth order would wait half a
  minute and be cancelled by the saga's timeout.
- **A fixed name for each reader** (Kafka's *static membership*), so that a restarted service gets its place back at once.
  Such a reader doesn't say goodbye at a normal stop either, so every new release would wait for the timeout.
- **Turning the circuit breaker off for the story.** It would show exactly 3 in 10, and a shop without its protection.

# e2e

**End-to-end tests:** the whole shop as a black box. An order goes in at the gateway (:8080) and the tests watch how
it ends across order-service, inventory-service, payment-service, Kafka, Postgres and Redis. Each service also has
its own tests (`./mvnw verify`); these check that they **work together**.

The suite runs the shop with **Docker Compose**, from the same container images as `docker compose --profile apps up`
(step 3.2), built from the current code. So it tests what actually ships, and it needs nothing but Docker: no JDK, no
jar build. Only the Python standard library is used (`urllib` for HTTP, `subprocess` for Docker and Kafka's
command-line tools in its container), plus pytest and ruff for development.

## Run
```bash
cd e2e && uv sync
uv run pytest
```
About 5 minutes on GitHub's machine; one file alone, such as `uv run pytest tests/test_saga.py`, a minute or two. Docker
Desktop must be running and `deploy/docker/.env` must exist (copy `.env.example`).
The suite:
1. builds the four images from the current code (2 s when nothing changed; a changed service about 10–20 s) and
   starts them, plus Postgres, Kafka and Redis if they aren't running (`up --build --wait`);
2. waits until every service is healthy **and** its Kafka listeners have their partitions;
3. runs the tests, recreating a container with other settings where a test needs it;
4. prints what it measured, such as how long an order took;
5. saves the four containers' logs to `e2e/logs/<service>.log` (not in Git) and removes the containers. Postgres,
   Kafka and Redis keep running.

It refuses to start (exit code 2) with a clear reason if Docker isn't running, `.env` is missing, or a port it needs
(8080, 18081, 8082, 8083) is in use: stop your own services, or the shop (`docker compose … --profile apps down`).
The passwords stay with Compose, which reads `.env` itself; the suite never reads them.

## What is tested
| File | What happens | What it checks |
|---|---|---|
| `test_contract.py` | everything the shop's website asks, and nine orders that make no sense | the ten products in the order of their numbers; 400 and nothing stored for a senseless order; 404 for a mistyped number; 202 in under 0.5 s; lists newest first; no customer id anywhere; a number and a version on every answer, and that number in the service's log; no address that switches the release |
| `test_duplicates.py` | a real `StockReserved` from `inventory.events`, sent again byte for byte (same key, same `eventId`) | payment-service logs "already has a COMPLETED payment; not charging again", still one payment, order and stock unchanged |
| `test_idempotency.py` | the same Idempotency-Key again: at once, after the order is done, and 20 times at the same moment | one order, one unit less; 422 for another order under the same key; 400 for a key that isn't one |
| `test_rate_limit.py` | 15 product reads without a token, as fast as possible | 10 × 200, 5 × 429 with `Retry-After` ≥ 1 and `X-RateLimit-Remaining: 0`; `gateway_ratelimit_rejected_total` up by exactly 5 |
| `test_release.py` | `make bad-release`, 1,000 reads and 1,000 orders at order-service, 50 reads through the gateway, `make rollback`, 300 more | between 25 and 35 % fail, reads like orders; no order exists that a 202 didn't announce; a key that failed is still free; orders already taken finish; products, health and metrics are untouched; log and metrics count exactly the failures the clients saw; after the rollback not one fails |
| `test_resilience.py` circuit breaker | inventory-service stopped, product reads; then started again | first 503 "can't be reached" (after retries), then the circuit opens: 503 in under 0.1 s; once inventory is back, test reads close it again |
| `test_resilience.py` timeout | an order while inventory-service is stopped | `CANCELLED TIMEOUT` after about 30 s; once inventory is back, it holds the stock and gives it back, and the payment that came too late is refunded |
| `test_resilience.py` no database | Postgres stopped | 503 + `Retry-After` in under 2 s from the services themselves; with Postgres back they answer without a restart |
| `test_saga.py` happy path | 2 × SKU-1 | `CONFIRMED`, total = 2 × price (priced by inventory), one `COMPLETED` payment of that amount, stock − 2 and nothing still held |
| `test_saga.py` step by step | 2 × SKU-5 and 1 × SKU-6 | `PENDING` without a total, then the units are held, then `CONFIRMED` within 5 s |
| `test_saga.py` out of stock | one desk mat (SKU-10) more than is left, alone and together with a keyboard | `CANCELLED OUT_OF_STOCK`, **no payment**, nothing held, not even the keyboard |
| `test_saga.py` payment failure | payment-service recreated with `PAYMENT_FAILURE_RATE=1.0`, then 1 × SKU-2 | `CANCELLED PAYMENT_FAILED`, one `FAILED` payment (`PROVIDER_ERROR`, after its retries), stock back to exactly where it was (the compensation) |
| `test_start_over.py` | a look back at every order of the run; then `make reset` and 100 customers who want one of the last three desk mats | no order changed after it was decided; the first day's products, prices and stock, no orders; exactly 3 `CONFIRMED` and 97 `OUT_OF_STOCK`, stock 0, nothing held |
| `test_stopping.py` | order-service told to stop while a request is half sent, then killed in the middle of an order | the request is finished first, exit code 143 in under 10 s; both times the orders on their way are confirmed after the restart |

**`make reset` deletes the shop's data.** So `test_start_over.py` skips everything after its first test unless you say
`E2E_RESET=true`. GitHub's machines are thrown away afterwards and always say it.

A few things the tests take care of:
- **Every test leaves the system as it found it.** payment-service is recreated with a healthy provider, inventory
  is started again, and the rate-limit test waits until the budget is full again.
- **Fixed settings for the run** (`SETTINGS` in `stack.py`): a healthy provider, 100 ms provider latency, the good
  release, the steps of an order at their usual pace, and the gateway's circuit open for **5 s, not 30**, to keep the run
  short. A value left in your shell can't change them.
- **Waiting, not sleeping.** Results are polled (every 0.3 s) until they are there. An order needs about 3 s.
- **Nobody is refused by accident.** The gateway lets a caller without a token send 10 requests a second per route. `call`
  in `shop.py` keeps to 9; only `test_rate_limit.py` hurries. The thousands of `test_release.py` go to order-service itself
  (`:18081`), where nothing counts them and no circuit breaker hides a failure.
- **Chance.** The bad release fails each request at random. With 1,000 reads and 1,000 orders, one of the two shares falls
  outside 25–35 % by chance alone about once in 1,000 runs.
- **Stock through the product cache.** A read that races a stock change can keep an old copy for up to the cache's
  60 s TTL (the known cache-aside limit, step 2.10). So stock checks allow 65 s; normally they pass in under 1 s.
- **Ready means Kafka-ready.** Healthy in Compose means ready for HTTP. A service counts as started only when its
  Kafka listeners also have their partitions; otherwise the first event could wait.
- **Every start is a new container** (`--force-recreate`), so a service's log holds only the current start.

## From the real runs
**37 tests on GitHub's machine** (2027-01-01, [run 53167884766](https://github.com/HARITH935/OpsPilot/actions/runs/53167884766)):
all passed at the first try, in 6 min 13 s. One of them was too kind, and only its time gave it away: the killed
order-service took 46 s. By default Kafka keeps a dead reader's place for 45 s. An order is cancelled after 30, and the
test accepted that. Now the place is free after 10 s, and the test wants the order confirmed. In
[the run after that](https://github.com/HARITH935/OpsPilot/actions/runs/53169800559) it was, 10 s after the kill: 5 min 3 s
for all 37.

**The first six tests on Docker Compose** (2026-11-05, MacBook Air M2, Docker with 3.8 GB):
- 3 runs in a row: **6 of 6 passed** each time, in 90–110 s. Starting the shop takes 26–41 s of that; the tests that
  recreate a container (resilience 26 s, payment failure 17 s) most of the rest.
- In Docker a stopped service is *gone from the network*, not *refusing*: each attempt waits for the gateway's 1 s
  connect timeout, so the first 503 comes after about 4.5 s (4 attempts) instead of under 1 s with jars. Once
  inventory was back, the circuit closed 3 s later.
- Testing the tests: each change below made its test fail.
  - a provider that refuses everything (`SETTINGS`) → the happy path fails (`CANCELLED`)
  - rate limiting switched off in the gateway (compose file) → the rate-limit test fails (15 × 200)
  - the circuit open for 60 s → the resilience test fails (not closed within 40 s)
  - port 8082 taken / Docker not running / no `.env` → exit code 2 with the reason

**Earlier, with the four jars** (step 2.12, 2026-11-04): 6 of 6 in 56–58 s three times; the same breakages caught,
plus payment-service's "already has a payment" check removed → the duplicate test fails. Interesting there: the second
safety net, the event's duplicate mark (`processed_events`), still stopped a second *stored* payment, but only after
the provider had been **charged a second time**. Counting stored payments alone wouldn't have noticed; the log check did.

## Develop
```bash
uv run ruff check . && uv run ruff format .
```
`stack.py` starts and stops the services with `docker compose` (the file `deploy/docker/docker-compose.yml`, profile
`apps`); `shop.py` is the client side: HTTP calls, waits, metrics, Kafka. A line added to `shop.measured` is printed at
the end of the run.

## In CI
[`.github/workflows/e2e.yml`](../.github/workflows/e2e.yml) runs the same suite on every PR (and push to `main`) that
touches `services/`, `e2e/`, `deploy/docker/` or the `Makefile`; it is a required check (`e2e`). The runner gets a `.env`
of its own, with a random, masked value for every password. Then it does what a newcomer would: `make up` on an empty
machine (2 min 43 s with `make fault-status` and `make down`), and `make test-e2e`. If anything fails, the services' and the
infrastructure's logs are kept 7 days.

A second job in the same workflow, `browser`, plays [a customer's whole story](../deskbasket/tests/real.spec.ts) on the shop's
website in front of these services, on a machine of its own.

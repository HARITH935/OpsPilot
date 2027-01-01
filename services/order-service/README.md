# order-service (:8081)

Orders API, order saga participant (with a timeout), transactional outbox.

## Run
Needs the local Postgres from `deploy/docker` running (see its README).
```bash
cd services
export DB_PASSWORD=$(grep '^ORDERS_DB_PASSWORD=' ../deploy/docker/.env | cut -d= -f2)
./mvnw -pl order-service spring-boot:run             # starts on :8081
SERVER_PORT=18081 ./mvnw -pl order-service spring-boot:run   # if 8081 is busy
```
On startup Flyway applies any new `db/migration/V*.sql` files, then Hibernate checks the entities match the tables.
Kafka (also in `deploy/docker`) is needed for events to go out. Without it the service still accepts orders; their
events wait in the outbox and are sent once Kafka is back.

## Test
```bash
cd services
./mvnw -pl order-service verify
```
Needs Docker running: the tests start their own throwaway Postgres, and the full-app tests a throwaway Kafka too
(Testcontainers), so they never touch the containers in `deploy/docker`.

## API
| Method + path | Success | Errors |
|---|---|---|
| `POST /api/orders` | **202** `{orderId, status}` + `Location: /api/orders/{id}` | 400 invalid body or key · 422 key reused with a different body |
| `GET /api/orders/{id}` | **200** order with its items | 404 unknown order, also for a number that is mistyped |
| `GET /api/orders?status=&page=&size=` | **200** `{content, page, size, totalElements, totalPages}`, newest first | 400 unknown status · page < 0 · size not 1–100 |

```bash
curl -i -X POST localhost:8081/api/orders -H 'Content-Type: application/json' \
     -H 'Idempotency-Key: 3f6c2a1e-retry-safe' \
     -d '{"customerId":"c-1","items":[{"sku":"SKU-1","qty":2}]}'
curl localhost:8081/api/orders/<orderId>
curl 'localhost:8081/api/orders?status=PENDING&page=0&size=20'
```

**What an order must look like**, else 400 and nothing is stored:
- `items`: 1 to 50, each product once. `qty`: a whole number from 1 to 1000.
- `customerId`: 1 to 64 letters, digits, `-` or `_`. A made-up guest id: a name or an e-mail address doesn't fit. It is
  stored and never returned (there is no login, so whoever has an order's number can read that order), and the log shows
  only its first 8 characters.
- The whole body: at most 64 KB.

A product that doesn't exist is no mistake at this point: only inventory knows the products, so the order is taken and then
cancelled (`UNKNOWN_PRODUCT`).

### Idempotency-Key (optional header, 1–128 letters, digits, `-` `_` `.` `:`)
Send a unique key (e.g. a UUID) with each new order and **reuse it when retrying** the same request:

| Situation | Result |
|---|---|
| New key | Order created → 202 |
| Same key + same body (a retry) | The **original** order → 202 + `Idempotent-Replayed: true`; nothing new is created |
| Same key + different body | **422** — the key belongs to another request |
| Same key sent concurrently | Still exactly one order: the `UNIQUE (idempotency_key)` constraint decides the winner, the others get its order |

The body is compared through a SHA-256 fingerprint stored with the key (`request_fingerprint`, migration V2).
The list endpoint returns summaries without items, so it never runs one extra query per order (N+1).
- **202 Accepted**, not 201: the order is stored, but stock and payment are processed afterwards (saga, Phase 2).
- `totalAmount` / `unitPrice` are `null` until inventory prices the order during the saga ([ADR 0004](../../docs/adr/0004-orders-priced-by-inventory.md)).
- Errors use **RFC 9457 Problem Details** (`application/problem+json`), with a `code` for programs and the request's
  number ([`common-web`](../common-web/README.md)). Validation errors list each bad field:
  `{"title":"Bad Request","status":400,"code":"VALIDATION_ERROR","errors":{"items[0].qty":"must be greater than 0"}}`

## Events
| Direction | Topic | Event | When / what order-service does |
|---|---|---|---|
| out | `orders.events` | `OrderCreated` `{orderId, customerId, items[sku, qty]}` | a new order is placed (not on an idempotent replay) |
| in | `inventory.events` | `StockReserved` `{orderId, items[sku, qty, unitPrice], totalAmount}` | copies the unit prices and total onto the order ([ADR 0004](../../docs/adr/0004-orders-priced-by-inventory.md)); the status is left to the payment result |
| in | `inventory.events` | `StockRejected` `{orderId, sku, reason}` | cancels the order with that reason (e.g. `OUT_OF_STOCK`) and announces `OrderCancelled` |
| in | `payments.events` | `PaymentCompleted` `{orderId, paymentId, amount}` | confirms the order and announces ↓ |
| out | `orders.events` | `OrderConfirmed` `{orderId}` | the order is final: paid, stock committed by inventory |
| in | `payments.events` | `PaymentFailed` `{orderId, paymentId, amount, reason}` | cancels the order with reason `PAYMENT_FAILED` and announces ↓ |
| out | `orders.events` | `OrderCancelled` `{orderId, reason}` | the order was cancelled: `OUT_OF_STOCK` / `UNKNOWN_PRODUCT`, `PAYMENT_FAILED` or `TIMEOUT`; inventory releases any stock still held |
| out | `orders.events` | `RefundRequested` `{orderId, paymentId}` | a `PaymentCompleted` arrived for an order already cancelled (saga timeout): payment gives the money back ([ADR 0006](../../docs/adr/0006-refund-late-payments.md)) |
| in | `payments.events` | `PaymentRefunded` `{orderId, paymentId, amount}` | nothing: the order stays cancelled |

Every event is keyed by the order id. `InventoryEventsListener` and `PaymentEventsListener` (both consumer group
`order-service`) handle each event once: the duplicate mark in `processed_events` is saved in the same transaction as
the change. An order is decided once (`PENDING` → `CONFIRMED` or `CANCELLED`).

**Price and payment result may arrive in either order.** They come on different topics, read by two listeners on
their own threads, so the payment result can be applied before the price. Pricing therefore works in any status (but
only once), and the order ends the same either way. If both listeners change the same order at the same moment,
`@Version` makes one fail and the error handler retries it 0.5 s later.
Outgoing events are written to the `outbox` table in the same transaction as the order, then sent by the outbox publisher from
[`common-messaging`](../common-messaging/README.md) (usually within ~0.1 s; at-least-once). Watch them arrive:
```bash
docker exec -it opspilot-kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 \
  --topic orders.events --from-beginning --formatter-property print.key=true
```
Unsent events: `SELECT event_type, aggregate_id, created_at FROM outbox WHERE published_at IS NULL;`

## Saga timeout
Every order must end `CONFIRMED` or `CANCELLED` within about 30 s, even if inventory or payment never answers.
`SagaTimeoutJob` looks every 5 s for orders still `PENDING` after `SAGA_TIMEOUT` (oldest first, at most 100 per run,
using the `(status, created_at)` index) and cancels each with reason `TIMEOUT`, announcing `OrderCancelled`, so
inventory releases the stock it holds.
- Each order is cancelled in its own small transaction. If a payment result, or a second copy of order-service, saves
  the order first, `@Version` makes the job's save fail: the job skips that order and the other change stands.
- **A result that arrives after the timeout** (`PaymentCompleted`, `PaymentFailed`, `StockRejected`) doesn't change
  the order, and is not retried or dead-lettered. A late `PaymentCompleted` means money was taken for a cancelled
  order, so order-service announces `RefundRequested` in the same transaction (logged as `WARN … asking for a refund`).
  payment-service refunds it and answers `PaymentRefunded` ([ADR 0006](../../docs/adr/0006-refund-late-payments.md)).
  Only order-service can see this reliably: the cancel and the payment result change the same order row.

Try it: run order-service and inventory-service but not payment-service, and place an order. About 30–35 s later it
is `CANCELLED` / `TIMEOUT`, and inventory's `reserved` count is back where it was. Start payment-service: it charges
the order late, order-service asks for a refund, and about a second later the payment is `REFUNDED`.

**Saga metrics** (step 6.4, at `/actuator/prometheus`): `saga_orders_total{outcome="confirmed|cancelled",reason}`
(reason = the cancel reason, `none` when confirmed) and the histogram `saga_duration_seconds{outcome}` from order
created to decided, with a bucket at 30 s, the SLO line. Counted after the transaction committed, once per order:
duplicates and late results are not counted. Plus `outbox_backlog_events` / `outbox_oldest_age_seconds` from
common-messaging (also in inventory and payment).

## The bad release
`RELEASE=v2-bad` starts this service as a bad release ([ADR 0048](../../docs/adr/0048-what-the-shop-may-count-on.md)): **3 in 10
requests to `/api/orders` fail** with 500 and the code `ORDER_SERVICE_ERROR`, reading an order included. It is the same image as
`v1`; only this setting differs (a **feature flag**: a behaviour that is switched by a setting, without a new build).
- A failed request stops before the controller. Nothing was read or saved, so no order was made and its
  Idempotency-Key is still free: trying again is safe.
- Products, health checks, metrics and orders that were already taken are not affected.
- **No address switches it.** In Docker Compose: `make bad-release`, `make rollback`, `make fault-status` (from the repo root).
- Where it shows: `X-Service-Version: v2-bad` on every answer; the label `release` on every metric; and one log line per
  failure, without a stack trace:
```
ERROR … OrderController.getOrder failed to handle the request (GET /api/orders/{id}): release=v2-bad error_code=ORDER_SERVICE_ERROR
```
A misspelt release stops the start: it must be `v1` or `v2-bad`.

## Operational endpoints
| Path | Purpose |
|---|---|
| `GET /actuator/health` | Overall health |
| `GET /actuator/health/liveness` | "Is the process alive?" — Kubernetes restarts the pod if this fails |
| `GET /actuator/health/readiness` | "Can it take traffic?" — Kubernetes stops sending requests if this fails |
| `GET /actuator/prometheus` | Metrics for Prometheus |

## Configuration
| Env var | Default | Meaning |
|---|---|---|
| `SERVER_PORT` | `8081` | HTTP port |
| `DB_URL` | `jdbc:postgresql://localhost:5432/orders` | JDBC URL of the orders database |
| `DB_USERNAME` | `orders_user` | Database login |
| `DB_PASSWORD` | — (required) | Database password |
| `KAFKA_BOOTSTRAP_SERVERS` | `localhost:9092` | Kafka address (`kafka:19092` from inside Docker) |
| `SAGA_TIMEOUT` | `30s` | A `PENDING` order older than this is cancelled (`TIMEOUT`); at least `1s` |
| `SAGA_TIMEOUT_CHECK_INTERVAL` | `5s` | How often the timeout job looks; an order can wait up to this much longer |
| `RELEASE` | `v1` | Which release this is: `v1`, or `v2-bad`, [the bad one](#the-bad-release). Anything else stops the start |
| `FAULT_FAIL_RATE` | `0.3` | With `v2-bad` only: the share of `/api/orders` requests that fail (0 … 1) |
| `CHAOS_ORDER_ERROR_RATE` | `0.0` | **Chaos flag** (scenario C05, ADR 0018): that share of `/api/orders` requests fails with 500, like a bad release (0 … 1; a WARN at start when on). Never `/actuator`, so the probes stay green. Set only by `chaos/run.py` |
| `CHAOS_MISSING_INDEX` | `false` | **Chaos flag** (scenario C03, ADR 0020): at startup the repeatable migration `R__chaos_missing_index.sql` drops `idx_orders_status_created_at`; back to `false` (a rollback) it creates it again (a WARN at start when on). Set only by `chaos/run.py` |
| `ORDER_HISTORY_SEED` | `0` | Old, finished orders added at startup by `R__order_history_seed.sql` (0 … 1000000; customer `history-seed`, no items), so the chaos lab's table is as big as a real shop's (ADR 0020). A new number replaces the old seed; 0 removes it. Only the chaos cluster sets it |

## Database
Migrations in `src/main/resources/db/migration/`:
- `V1__init.sql`: `orders`, `order_items`, `outbox`, `processed_events` + indexes
- `V2__add_request_fingerprint.sql`: `orders.request_fingerprint` + CHECK (key and fingerprint always together)
- `V3__outbox_traceparent.sql`: the trace an event belongs to (step 6.3)
- `V4__longer_idempotency_keys.sql`: keys of up to 128 characters

Never edit a merged migration — add the next `V<n>__...sql`.

Two repeatable migrations (`R__`, ADR 0020) run again whenever their text changes, and their text includes a setting,
so they run again whenever that setting changes:
- `R__chaos_missing_index.sql`: drops or re-creates `idx_orders_status_created_at` (`CHAOS_MISSING_INDEX`, C03)
- `R__order_history_seed.sql`: adds `ORDER_HISTORY_SEED` old orders, or removes them, then `ANALYZE orders` so the planner knows the new size at once (not a minute later, when autovacuum looks)

Editing one of these files makes Flyway run it once more on every database, so keep them safe to repeat.

## Packages
`controller` → `service` → `repository` → database. `dto` = API shapes, `model` = JPA entities,
`service` also holds `SagaTimeoutJob`. `event` = the Kafka listeners (`InventoryEventsListener`, `PaymentEventsListener`; the outbox itself lives in `common-messaging`), `config` = Spring config
(`MessagingConfig` turns on scheduling: the outbox publisher and the timeout job; `SagaProperties` = the timeout settings;
`BadRelease` and `ChaosFaults` = the two switches that make requests fail, both through `FailSomeRequests`), `exception` = error handling.

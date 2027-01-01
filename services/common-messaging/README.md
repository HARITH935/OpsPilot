# common-messaging

The **transactional outbox** and **idempotent consumers**, shared by all services (from Phase 2, [ADR 0005](../../docs/adr/0005-phase2-foundations.md)):
a service saves an event in the same database transaction as its business change, and a background job sends it to
Kafka afterwards. A Spring library (a normal `.jar`): a service uses it by importing `MessagingConfiguration`.
Consumers get a duplicate check and shared retry / dead-letter rules (step 2.3).

## Why an outbox
A service must change its own data **and** tell the others. Done as two separate steps, a crash in between either
loses the event (the saga is stuck) or announces a change that was never saved. With the outbox, the event is just
another row written in the same transaction: both are saved, or neither. Sending happens later, and may be repeated.

```
OrderService.createOrder ──one transaction──►  orders row  +  outbox row (published_at = NULL)
OutboxPublisher (every 0.5 s) ──► lock unsent rows ──► send to Kafka, wait for "stored" ──► published_at = now()
```

## Use it in a service
```java
@Configuration(proxyBeanMethods = false)
@EnableScheduling                       // the publisher is a @Scheduled job
@Import(MessagingConfiguration.class)
class MessagingConfig { }
```
```java
@Transactional
public void reserve(...) {
    ...                                                     // the business change
    outboxWriter.write(new StockReserved(orderId, items, total));   // same transaction
}
```
Plus `spring.kafka.bootstrap-servers` in the service's `application.yml`, the `outbox` table (every service's
`V1__init.sql` creates it, with `traceparent` added in step 6.3), and a `MeterRegistry` (Actuator provides it). Put the two annotations on a separate `@Configuration` class, not on the application
class: test slices such as `@WebMvcTest` skip such classes, so controller tests don't need Kafka.

## How it behaves
| Part | Behaviour |
|---|---|
| `OutboxWriter.write(payload)` | Wraps the payload in an `EventEnvelope` and inserts it (`id` = event id, `payload` = the envelope JSON). **Refuses to run without a transaction** (`Propagation.MANDATORY`). |
| `OutboxPublisher` | Every 0.5 s, in one transaction per batch of up to 100: `SELECT … FOR UPDATE SKIP LOCKED` the oldest unsent rows, send each to its event type's topic with **key = order id**, wait for Kafka's acknowledgement, mark it published. A full batch is followed by the next one at once. |
| Kafka down | The send fails within ~5–10 s; the publisher logs one WARN, **stops the batch** (so no later event overtakes the failed one) and retries in the next run. The service keeps accepting requests; events wait in the table. |
| Several copies of a service | `SKIP LOCKED` makes each publisher skip rows another one has locked: every event is sent once, in parallel. |
| Delivery guarantee | **At-least-once.** If the service dies after Kafka stored an event but before the row is marked, the event is sent again, so consumers drop duplicates by `eventId` (below). |
| Tracing (step 6.3) | `OutboxWriter` saves the current trace as a W3C `traceparent` in the row (and its id in the envelope's `traceId`); `OutboxPublisher` makes it current again while it sends, so the OpenTelemetry agent continues the same trace into Kafka and the next service: one order = one trace. Without the agent nothing is saved and nothing changes. |
| Backlog metrics (step 6.4) | `OutboxBacklog` counts the unsent rows and ages the oldest every 15 s (its own small query, so a slow database can't slow the metrics page): `outbox_backlog_events`, `outbox_oldest_age_seconds`. Both stay near 0 normally; growing numbers mean Kafka is slow or down. Database unreachable → NaN, not an old number. |

Producer settings (`MessagingConfiguration`): `acks=all` (sent = stored), `max.block.ms=5000`,
`request.timeout.ms=5000`, `delivery.timeout.ms=10000` (the defaults would wait up to 1–2 minutes). Spring's default
producer listener, which would log every failure a second time as an ERROR with the event's content, is replaced by
a silent one: the publisher's WARN line is enough.

The table is read and written with plain SQL (`JdbcClient`), not a JPA entity: the important SQL (the lock, and the
"insert if not seen before" check in step 2.3) is SQL anyway, and services don't have to scan shared entities.
Postgres hands `jsonb` back with its keys reordered, so the publisher reads the envelope and writes it again with
`EventJson`: Kafka always gets exactly the contract's format.

## Consumers: duplicates, retries, dead letters
```java
@KafkaListener(topics = Topics.ORDERS)
void on(String message) {
    EventEnvelope event = EventJson.read(message);
    // in the service, inside ONE transaction (retried as a whole on a conflict):
    //   if (!processedEvents.markProcessed(event.eventId())) return;   // a duplicate: skip it
    //   ...the business change...;  outboxWriter.write(answer);
}
```
| Part | Behaviour |
|---|---|
| `ProcessedEvents.markProcessed(eventId)` | `INSERT INTO processed_events … ON CONFLICT DO NOTHING`: **true the first time, false for a duplicate**. Must share the transaction of the handling (`MANDATORY`): if the handling fails, the mark is rolled back too and the redelivery runs again. |
| Consumer group | `spring.application.name`, e.g. `inventory-service`. Kafka stores per group how far it has read (the offset), so a restart continues where it stopped. |
| A service that was killed | It can't say goodbye, so Kafka keeps its place until no heartbeat has come for `session.timeout.ms`. **10 s here; Kafka's default is 45 s**, and an order has only 30 (the saga timeout). One that is told to stop leaves its group at once. |
| First start of a group | `auto.offset.reset=earliest`: reads the topic from the beginning, so events sent before the service existed are not missed. |
| A listener throws | Retried 3 times, after 0.5 s, 1 s, 2 s. Still failing → moved to **`<topic>.dlq`** (same partition, error details in `kafka_dlt-*` headers), logged as one WARN `Moving message … to ….dlq: <reason>`, and the next message is processed. |
| Unreadable message | Bad JSON or an unknown event type (`JacksonException`, `IllegalArgumentException`) can't get better: moved to the DLQ **at once**, without retries. |

Read a dead-letter topic with its error headers:
```bash
docker exec opspilot-kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 \
  --topic orders.events.dlq --from-beginning --formatter-property print.key=true --formatter-property print.headers=true
```

## Steps one can watch
An order is through in 1–2 s: too fast for somebody who wants to see it go from step to step. `saga.step-delay` in a
service's `application.yml` is the least time its step takes; 0 unless set, at most 10 s. Only Docker Compose sets it (1 s
for reserving, 1.5 s for paying). Kubernetes doesn't: the chaos lab and the trained detector need the services' real speed.
```java
stepDelay.waitSince(event);   // before the business change
```
**`StepDelay` counts from the moment the event was made, not from when its turn comes.** A listener handles one message after
the other. With a plain `sleep` of 1 s the thirtieth order would wait 30 s and be cancelled by the saga's timeout. Counted
like this, all of them wait at the same time, and an event that has already waited long enough is handled at once.

## Build and test
```bash
cd services
./mvnw -pl common-messaging -am verify
```
Needs Docker: the tests start a throwaway Postgres (with the two tables from `src/test/resources/schema.sql`) and a
throwaway Kafka (`apache/kafka:4.2.2`, topics with 3 partitions, auto-create off).

| Test | Proves |
|---|---|
| `StepDelayTest` (no Docker) | waits only what is left since the event; ten orders wait side by side, not one after the other; never longer than the delay, even if the sender's clock is ahead; 0 waits not at all; an impossible value stops the start |
| `OutboxWriterIntegrationTest` | the row holds the whole envelope; no transaction → refused; rollback → no event |
| `OutboxPublisherTest` (Mockito) | topic + key; stops at the first failed send and marks only what Kafka stored; Kafka unreachable → nothing marked; a full batch is followed by the next |
| `OutboxPublisherIntegrationTest` | each event sent once, in the contract format, one order's events in one partition and in order; events go to their type's topic; **4 publishers at once on 300 events → each sent exactly once** (without the lock: 1200 sends); producer settings applied |
| `ProcessedEventsIntegrationTest` | true first, false for a duplicate; a rolled-back handling can run again; no transaction → refused |
| `DeadLetterIntegrationTest` (with `TestListener`) | always failing → 4 deliveries, then the DLQ with the same value, partition and error headers; unreadable → DLQ after 1 delivery; a good message → handled once, not dead-lettered; consumer group + `earliest` applied |

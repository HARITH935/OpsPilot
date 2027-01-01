# common-web

What every HTTP answer of the shop has in common, in one place instead of four ([ADR 0048](../../docs/adr/0048-what-the-shop-may-count-on.md)).
A Spring library (a normal `.jar`), like [`common-messaging`](../common-messaging/README.md).

## What a client gets
Every answer that comes through the gateway has two headers:

| Header | Example | What it is for |
|---|---|---|
| `X-Request-Id` | `3f0c…-…` (a UUID) | The number of this request. The gateway makes it, tells the service, and both write it in their log lines. So the number on a customer's error leads to what happened |
| `X-Service-Version` | `v1` | Which version answered: order-service's release (`v1`, `v2-bad`), `stock-1.0.0`, `payment-1.0.0`, or `gateway-1.0.0` if no service was asked |

Every error is a `ProblemDetail` (RFC 9457) with two more fields:
```json
{"title":"Order not found","status":404,"detail":"Order abc does not exist","instance":"/api/orders/abc",
 "code":"NOT_FOUND","requestId":"3f0c5a52-7b1e-4f0e-9c55-0a4f6f1f2b11"}
```
`title` and `detail` are sentences for people and may be reworded. **`code` is a fixed word for programs:**

| Status | `code` |
|---|---|
| 400 | `VALIDATION_ERROR` |
| 404 | `NOT_FOUND` |
| 422 for an Idempotency-Key that belongs to another order | `IDEMPOTENCY_KEY_REUSED` |
| 429 | `RATE_LIMITED` |
| 500 | `INTERNAL_ERROR`; from the bad release `ORDER_SERVICE_ERROR` |
| 503 | `SERVICE_UNAVAILABLE` |
| any other | the status's own name, e.g. `METHOD_NOT_ALLOWED`, `UNAUTHORIZED` |

**No database: 503, not 500.** A request that gets no database connection is answered "try again" with
`Retry-After: 2`. Nothing was changed, so trying again is safe. How long it waits for a connection first is Hikari's
`connection-timeout`: 30 s unless set, 1.5 s in [`deploy/docker`](../../deploy/docker/README.md), so that the answer comes
before the gateway gives up (2 s, then 504).

## Use it in a service
```java
@SpringBootApplication
@Import(WebConfiguration.class)   // on the application class, so that @WebMvcTest has it too
public class OrderServiceApplication { }
```
Plus `spring.application.version` in the service's `application.yml`: without it the service doesn't start.

| Class | What it does |
|---|---|
| `RequestInfoFilter` | The outermost filter: writes `X-Service-Version`, and puts the request's number into the **MDC** ("mapped diagnostic context": values the logger adds to each line of this thread) as `request_id`. Only a UUID is accepted: nobody writes a text of their own into our log |
| `ErrorFields` | Adds `code` and `requestId` to every `ProblemDetail`, whether our own handler made it or Spring did. A `code` that a handler has already set stays |
| `DatabaseDownHandler` | The 503 above. Runs before the service's own handler, whose last resort is 500 |
| `WebConfiguration` | Brings the three into a service |
| `AnswerHeaders` | The names of the headers |

The gateway uses `ErrorFields` and the names, but has a filter of its own (`RequestNumberFilter`): it makes the numbers.

## Test
```bash
cd services
./mvnw -pl common-web verify   # no Docker needed
```
`WebConfigurationTest` runs a small controller through the real filter and error handling: both headers, a code for every
error, the number in the log and gone afterwards, a text that is no UUID ignored, 503 without a database.

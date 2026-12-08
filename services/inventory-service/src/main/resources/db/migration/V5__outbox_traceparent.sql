-- The trace an event was written in (step 6.3), as a W3C traceparent: "00-<trace id>-<span id>-<flags>", the same text
-- that travels in HTTP and Kafka headers. OutboxPublisher continues that trace when it sends the event later, so one
-- order is one trace across all services. Empty (NULL) without tracing, e.g. in Docker Compose.
-- TEXT, not VARCHAR(55): a longer future traceparent version must never make a business write fail.
ALTER TABLE outbox ADD COLUMN traceparent TEXT;

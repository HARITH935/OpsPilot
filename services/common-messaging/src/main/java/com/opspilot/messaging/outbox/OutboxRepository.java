package com.opspilot.messaging.outbox;

import com.opspilot.events.EventEnvelope;
import org.springframework.jdbc.core.simple.JdbcClient;

import java.time.Instant;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.List;
import java.util.UUID;

/**
 * Reads and writes the outbox table with plain SQL. Every service has the same table (in its V1 migration):
 * id = the event id, payload = the whole envelope as JSON, published_at stays empty until Kafka has the event;
 * traceparent (added in each service's migration of step 6.3) = the trace the event was written in.
 */
public class OutboxRepository {

    /** The unsent events: how many, and when the oldest was written (null when none waits). */
    record Backlog(long events, Instant oldest) {
    }

    private final JdbcClient jdbc;

    public OutboxRepository(JdbcClient jdbc) {
        this.jdbc = jdbc;
    }

    void insert(EventEnvelope envelope, String json, String traceparent) {
        jdbc.sql("""
                        INSERT INTO outbox (id, aggregate_id, event_type, payload, created_at, traceparent)
                        VALUES (:id, :aggregateId, :eventType, CAST(:payload AS jsonb), :createdAt, :traceparent)
                        """)
                .param("id", envelope.eventId())
                .param("aggregateId", envelope.aggregateId())
                .param("eventType", envelope.eventType())
                .param("payload", json)
                .param("createdAt", envelope.occurredAt().atOffset(ZoneOffset.UTC))   // the JDBC type for TIMESTAMPTZ
                .param("traceparent", traceparent)   // null without tracing
                .update();
    }

    /**
     * The oldest unsent rows, locked until the current transaction ends. SKIP LOCKED: rows that another publisher
     * (a second copy of the service) has locked are skipped instead of waited for, so no row is sent twice at once.
     */
    List<OutboxRow> lockUnpublished(int limit) {
        return jdbc.sql("""
                        SELECT id, payload::text AS payload, traceparent
                        FROM outbox
                        WHERE published_at IS NULL
                        ORDER BY created_at
                        LIMIT :limit
                        FOR UPDATE SKIP LOCKED
                        """)
                .param("limit", limit)
                .query((rs, rowNum) -> new OutboxRow(rs.getObject("id", UUID.class), rs.getString("payload"),
                        rs.getString("traceparent")))
                .list();
    }

    /** For the backlog metrics (OutboxBacklog). Counts only unsent rows: the partial index on them keeps it cheap. */
    Backlog backlog() {
        return jdbc.sql("SELECT count(*) AS events, min(created_at) AS oldest FROM outbox WHERE published_at IS NULL")
                .query((rs, rowNum) -> {
                    OffsetDateTime oldest = rs.getObject("oldest", OffsetDateTime.class);   // null: nothing waits
                    return new Backlog(rs.getLong("events"), oldest == null ? null : oldest.toInstant());
                })
                .single();
    }

    void markPublished(List<UUID> ids) {
        if (ids.isEmpty()) {
            return;   // "IN ()" is not valid SQL
        }
        jdbc.sql("UPDATE outbox SET published_at = now() WHERE id IN (:ids)")
                .param("ids", ids)   // the list becomes IN (?, ?, ...)
                .update();
    }
}

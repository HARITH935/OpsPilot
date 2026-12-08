package com.opspilot.messaging.outbox;

import com.opspilot.messaging.TestcontainersConfiguration;
import io.micrometer.core.instrument.MeterRegistry;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.jdbc.core.simple.JdbcClient;

import java.time.Duration;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.within;

// The backlog query against a real Postgres (Testcontainers): only unsent rows count, the oldest of them sets the age
@SpringBootTest
@Import(TestcontainersConfiguration.class)
class OutboxBacklogIntegrationTest {

    @Autowired
    private OutboxBacklog backlog;

    @Autowired
    private MeterRegistry meters;

    @Autowired
    private JdbcClient jdbc;

    @BeforeEach
    void emptyTheOutbox() {
        jdbc.sql("DELETE FROM outbox").update();
    }

    @Test
    void countsOnlyUnsentEventsAndAgesTheOldest() {
        OffsetDateTime now = OffsetDateTime.now(ZoneOffset.UTC);
        insert(now.minus(Duration.ofMinutes(10)), now.minus(Duration.ofMinutes(9)));   // sent long ago: not counted
        insert(now.minus(Duration.ofSeconds(90)), null);                              // waiting 90 s: the oldest
        insert(now.minus(Duration.ofSeconds(5)), null);

        backlog.measure();

        assertThat(meters.get("outbox.backlog").gauge().value()).isEqualTo(2);
        assertThat(meters.get("outbox.oldest.age").gauge().value()).isCloseTo(90, within(5.0));
    }

    @Test
    void anEmptyOutboxIsZero() {
        backlog.measure();

        assertThat(meters.get("outbox.backlog").gauge().value()).isZero();
        assertThat(meters.get("outbox.oldest.age").gauge().value()).isZero();
    }

    private void insert(OffsetDateTime createdAt, OffsetDateTime publishedAt) {
        jdbc.sql("""
                        INSERT INTO outbox (id, aggregate_id, event_type, payload, created_at, published_at)
                        VALUES (:id, :aggregateId, 'OrderConfirmed', '{}'::jsonb, :createdAt, :publishedAt)""")
                .param("id", UUID.randomUUID())
                .param("aggregateId", UUID.randomUUID())
                .param("createdAt", createdAt)
                .param("publishedAt", publishedAt)
                .update();
    }
}

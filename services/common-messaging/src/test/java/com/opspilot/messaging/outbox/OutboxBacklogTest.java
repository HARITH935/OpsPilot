package com.opspilot.messaging.outbox;

import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.dao.DataAccessResourceFailureException;

import java.time.Instant;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.within;
import static org.mockito.Mockito.when;

// The backlog metrics with the database replaced by a Mockito mock (the real query: OutboxBacklogIntegrationTest)
@ExtendWith(MockitoExtension.class)
class OutboxBacklogTest {

    @Mock
    private OutboxRepository repository;

    private final MeterRegistry meters = new SimpleMeterRegistry();
    private OutboxBacklog backlog;

    @BeforeEach
    void setUp() {
        backlog = new OutboxBacklog(repository, meters);
    }

    @Test
    void zeroBeforeTheFirstMeasurement() {   // the gauges exist from the start, not "missing"
        assertThat(events()).isZero();
        assertThat(oldestAge()).isZero();
    }

    @Test
    void showsHowManyWaitAndHowLongTheOldestHasWaited() {
        when(repository.backlog()).thenReturn(new OutboxRepository.Backlog(3, Instant.now().minusSeconds(60)));

        backlog.measure();

        assertThat(events()).isEqualTo(3);
        assertThat(oldestAge()).isCloseTo(60, within(1.0));
    }

    @Test
    void anEmptyOutboxIsZero() {
        when(repository.backlog()).thenReturn(new OutboxRepository.Backlog(0, null));

        backlog.measure();

        assertThat(events()).isZero();
        assertThat(oldestAge()).isZero();
    }

    @Test
    void anUnreachableDatabaseShowsUnknownNotAnOldNumber() {
        when(repository.backlog()).thenReturn(new OutboxRepository.Backlog(2, Instant.now()))
                .thenThrow(new DataAccessResourceFailureException("connection refused"));

        backlog.measure();
        backlog.measure();   // the database is gone now

        assertThat(events()).isNaN();
        assertThat(oldestAge()).isNaN();
    }

    private double events() {
        return meters.get("outbox.backlog").gauge().value();
    }

    private double oldestAge() {
        return meters.get("outbox.oldest.age").gauge().value();
    }
}

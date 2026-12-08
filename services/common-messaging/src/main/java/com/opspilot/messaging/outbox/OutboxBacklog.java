package com.opspilot.messaging.outbox;

import io.micrometer.core.instrument.Gauge;
import io.micrometer.core.instrument.MeterRegistry;
import org.springframework.dao.DataAccessException;
import org.springframework.scheduling.annotation.Scheduled;

import java.time.Duration;
import java.time.Instant;

/**
 * The outbox backlog as metrics (step 6.4): how many events wait to be sent to Kafka, and how long the oldest has
 * waited. Normally both stay near 0 (the publisher runs every 0.5 s); growing numbers mean Kafka is slow or
 * unreachable, and the rest of the saga is stuck behind them. Prometheus: {@code outbox_backlog_events} and
 * {@code outbox_oldest_age_seconds}.
 * <p>
 * Measured by its own small query every 15 s, not when Prometheus asks: a slow or unreachable database must not make
 * the whole metrics page slow. Prometheus reads the last measured values.
 */
public class OutboxBacklog {

    private final OutboxRepository repository;
    // Written by the scheduler's thread, read by the one that answers Prometheus: volatile makes each write visible
    private volatile double events;
    private volatile double oldestAgeSeconds;

    public OutboxBacklog(OutboxRepository repository, MeterRegistry meters) {
        this.repository = repository;
        // A gauge reads a current value when asked (unlike a counter, it can go down)
        Gauge.builder("outbox.backlog", this, backlog -> backlog.events)
                .description("Events in the outbox not yet sent to Kafka")
                .baseUnit("events")
                .register(meters);
        Gauge.builder("outbox.oldest.age", this, backlog -> backlog.oldestAgeSeconds)
                .description("How long the oldest unsent event has waited (0 when none waits)")
                .baseUnit("seconds")
                .register(meters);
    }

    /** Runs on its own once the service has scheduling turned on (@EnableScheduling); tests call it directly. */
    @Scheduled(fixedDelay = 15_000)   // ms; about Prometheus' scrape interval
    public void measure() {
        try {
            OutboxRepository.Backlog backlog = repository.backlog();
            events = backlog.events();
            oldestAgeSeconds = backlog.oldest() == null
                    ? 0
                    // created_at is written with the service's clock, so it is read with the same kind of clock
                    : Math.max(0, Duration.between(backlog.oldest(), Instant.now()).toMillis() / 1000.0);
        } catch (DataAccessException e) {
            // Database not reachable: show "unknown" (NaN, a gap in the graph) instead of an old number that looks
            // fine. No log line here: the publisher's failing runs already report it.
            events = Double.NaN;
            oldestAgeSeconds = Double.NaN;
        }
    }
}

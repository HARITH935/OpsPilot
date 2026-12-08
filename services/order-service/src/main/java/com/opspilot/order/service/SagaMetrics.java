package com.opspilot.order.service;

import com.opspilot.order.model.Order;
import com.opspilot.order.model.OrderStatus;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;
import org.springframework.stereotype.Component;

import java.time.Duration;
import java.time.Instant;

/**
 * How order sagas end (step 6.4): for the Saga Health dashboard and the SLO "an order is decided within 30 s".
 * Prometheus: {@code saga_orders_total{outcome, reason}} and the histogram {@code saga_duration_seconds{outcome}}.
 * OrderService calls it only after its transaction committed, so a change that was rolled back is never counted.
 */
@Component
public class SagaMetrics {

    // The histogram's buckets (Prometheus' "le" label). 30 s is the saga timeout and the SLO line; timed-out orders
    // land in the 60 s bucket, since the timeout job runs a few seconds after the 30 s.
    private static final Duration[] BUCKETS = {
            Duration.ofMillis(100), Duration.ofMillis(250), Duration.ofMillis(500), Duration.ofSeconds(1),
            Duration.ofMillis(2500), Duration.ofSeconds(5), Duration.ofSeconds(10), Duration.ofSeconds(30),
            Duration.ofSeconds(60)};

    private final MeterRegistry meters;

    public SagaMetrics(MeterRegistry meters) {
        this.meters = meters;
        // Registered now, so both show 0 (not "missing") from the start: a dashboard can divide by them at once
        duration("confirmed");
        duration("cancelled");
    }

    /** An order that just ended, CONFIRMED or CANCELLED: counted with its reason, and how long it took. */
    void ended(Order order) {
        String outcome = order.getStatus() == OrderStatus.CONFIRMED ? "confirmed" : "cancelled";
        // The reasons are a short fixed list (OUT_OF_STOCK, UNKNOWN_PRODUCT, PAYMENT_FAILED, TIMEOUT): each value is
        // its own time series in Prometheus, so a tag must never hold something unbounded like an order id
        String reason = order.getCancelReason() == null ? "none" : order.getCancelReason();
        Counter.builder("saga.orders")
                .description("Orders whose saga ended, by outcome and cancel reason")
                .tag("outcome", outcome)
                .tag("reason", reason)
                .register(meters)   // the same counter comes back every time for the same name and tags
                .increment();
        duration(outcome).record(Duration.between(order.getCreatedAt(), Instant.now()));
    }

    private Timer duration(String outcome) {
        return Timer.builder("saga.duration")
                .description("Time from order created to confirmed or cancelled")
                .tag("outcome", outcome)
                .serviceLevelObjectives(BUCKETS)   // publishes these buckets as a histogram
                .register(meters);
    }
}

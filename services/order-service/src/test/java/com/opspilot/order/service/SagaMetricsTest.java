package com.opspilot.order.service;

import com.opspilot.order.model.Order;
import io.micrometer.core.instrument.Timer;
import io.micrometer.core.instrument.distribution.CountAtBucket;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import org.junit.jupiter.api.Test;
import org.springframework.test.util.ReflectionTestUtils;

import java.time.Instant;
import java.util.Arrays;
import java.util.concurrent.TimeUnit;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.within;

// Pure unit test: an in-memory meter registry instead of Prometheus
class SagaMetricsTest {

    private final SimpleMeterRegistry meters = new SimpleMeterRegistry();
    private final SagaMetrics metrics = new SagaMetrics(meters);

    @Test
    void bothOutcomesExistFromTheStart() {
        assertThat(duration("confirmed").count()).isZero();
        assertThat(duration("cancelled").count()).isZero();
    }

    @Test
    void aConfirmedOrderIsCountedWithHowLongItTook() {
        Order order = createdSecondsAgo(2);
        order.confirm();

        metrics.ended(order);

        assertThat(orders("confirmed", "none")).isEqualTo(1);
        assertThat(duration("confirmed").count()).isEqualTo(1);
        assertThat(duration("confirmed").totalTime(TimeUnit.SECONDS)).isCloseTo(2, within(0.5));
        assertThat(duration("cancelled").count()).isZero();
    }

    @Test
    void aCancelledOrderIsCountedWithItsReason() {
        Order outOfStock = createdSecondsAgo(1);
        outOfStock.cancel("OUT_OF_STOCK");
        Order timedOut = createdSecondsAgo(33);
        timedOut.cancel("TIMEOUT");

        metrics.ended(outOfStock);
        metrics.ended(timedOut);

        assertThat(orders("cancelled", "OUT_OF_STOCK")).isEqualTo(1);
        assertThat(orders("cancelled", "TIMEOUT")).isEqualTo(1);
        assertThat(duration("cancelled").count()).isEqualTo(2);
    }

    @Test
    void theHistogramSplitsAt30Seconds() {   // the SLO: "an order is decided within 30 s"
        Order fast = createdSecondsAgo(3);
        fast.confirm();
        Order slow = createdSecondsAgo(40);
        slow.cancel("TIMEOUT");

        metrics.ended(fast);
        metrics.ended(slow);

        // "le" buckets count everything up to their limit: 1 order took at most 30 s, both at most 60 s
        assertThat(bucket("confirmed", 30)).isEqualTo(1);
        assertThat(bucket("cancelled", 30)).isZero();
        assertThat(bucket("cancelled", 60)).isEqualTo(1);
    }

    private Order createdSecondsAgo(long seconds) {
        Order order = new Order("c-1");
        // Normally set by JPA when the order is saved; this test has no database
        ReflectionTestUtils.setField(order, "createdAt", Instant.now().minusSeconds(seconds));
        return order;
    }

    private double orders(String outcome, String reason) {
        return meters.get("saga.orders").tag("outcome", outcome).tag("reason", reason).counter().count();
    }

    private Timer duration(String outcome) {
        return meters.get("saga.duration").tag("outcome", outcome).timer();
    }

    private double bucket(String outcome, long seconds) {
        return Arrays.stream(duration(outcome).takeSnapshot().histogramCounts())
                .filter(b -> b.bucket(TimeUnit.SECONDS) == seconds)
                .mapToDouble(CountAtBucket::count)
                .findFirst().orElseThrow();
    }
}

package com.opspilot.messaging.consumer;

import com.opspilot.events.EventEnvelope;
import com.opspilot.events.OrderConfirmed;
import org.junit.jupiter.api.Test;

import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import java.util.stream.Stream;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class StepDelayTest {

    private final StepDelay delay = new StepDelay(Duration.ofMillis(400));

    @Test
    void waitsWhatIsLeftSinceTheEvent() {
        assertThat(timed(() -> delay.waitSince(eventFrom(Instant.now())))).isBetween(350L, 1_000L);
        assertThat(timed(() -> delay.waitSince(eventFrom(Instant.now().minusMillis(300))))).isBetween(50L, 350L);
        assertThat(timed(() -> delay.waitSince(eventFrom(Instant.now().minusSeconds(5))))).isLessThan(50);
    }

    @Test
    void ordersWaitSideBySideNotOneAfterTheOther() {
        Instant now = Instant.now();
        List<EventEnvelope> tenOrdersAtOnce = Stream.generate(() -> eventFrom(now)).limit(10).toList();

        // One listener thread, as in the services: ten orders take about one delay, not ten (4 s)
        assertThat(timed(() -> tenOrdersAtOnce.forEach(delay::waitSince))).isLessThan(1_000);
    }

    @Test
    void neverWaitsLongerThanTheDelayEvenIfTheSendersClockIsAhead() {
        assertThat(timed(() -> delay.waitSince(eventFrom(Instant.now().plusSeconds(3))))).isBetween(350L, 1_000L);
    }

    @Test
    void askedToStopItSkipsTheRestOfTheWaitAndKeepsTheFlag() {
        Thread.currentThread().interrupt();   // as if the service were shutting down

        long took = timed(() -> new StepDelay(Duration.ofSeconds(10)).waitSince(eventFrom(Instant.now())));

        assertThat(Thread.interrupted()).isTrue();   // also clears the flag for the next test
        assertThat(took).isLessThan(5_000);
    }

    @Test
    void acceptsOnlyNothingToTenSeconds() {
        assertThat(timed(() -> new StepDelay(Duration.ZERO).waitSince(eventFrom(Instant.now())))).isLessThan(50);
        assertThatThrownBy(() -> new StepDelay(Duration.ofMillis(-1))).hasMessageContaining("0 to 10 seconds");
        assertThatThrownBy(() -> new StepDelay(Duration.ofSeconds(11))).hasMessageContaining("0 to 10 seconds");
    }

    private static EventEnvelope eventFrom(Instant occurredAt) {
        UUID order = UUID.randomUUID();
        return new EventEnvelope(UUID.randomUUID(), "OrderConfirmed", order, occurredAt, null, 1, new OrderConfirmed(order));
    }

    private static long timed(Runnable call) {
        long start = System.nanoTime();
        call.run();
        return Duration.ofNanos(System.nanoTime() - start).toMillis();
    }
}

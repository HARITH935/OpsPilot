package com.opspilot.inventory.event;

import com.opspilot.events.EventEnvelope;
import com.opspilot.events.EventJson;
import com.opspilot.events.OrderCancelled;
import com.opspilot.events.OrderCreated;
import com.opspilot.inventory.config.ChaosProperties;
import com.opspilot.inventory.service.ReservationService;
import com.opspilot.messaging.consumer.StepDelay;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;

import java.time.Duration;
import java.util.List;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;

// The two waits before a message is handled: RESERVE_DELAY_MS (new orders only, StepDelay) and the chaos flag
// CHAOS_CONSUMER_DELAY_MS (every message, scenario C07)
class OrderEventsListenerTest {

    private static final StepDelay NO_STEP_DELAY = new StepDelay(Duration.ZERO);
    private static final ChaosProperties NO_CHAOS = new ChaosProperties(Duration.ZERO, false);

    private final ReservationService reservations = mock(ReservationService.class);
    private final OrderCreated created =
            new OrderCreated(UUID.randomUUID(), "c-1", List.of(new OrderCreated.Item("SKU-1", 1)));
    private final EventEnvelope event = EventEnvelope.of(created, "trace-1");
    private final String message = EventJson.write(event);

    @AfterEach
    void clearInterruptFlag() {
        Thread.interrupted();   // a test below leaves it set on purpose; it must not leak into the next test
    }

    @Test
    void withTheFlagOffAMessageIsHandledAtOnce() {
        OrderEventsListener listener = new OrderEventsListener(reservations, NO_STEP_DELAY, NO_CHAOS);
        listener.on(message);   // the first call loads the JSON classes: not timed

        long took = timed(() -> listener.on(message));

        assertThat(took).isLessThan(100);
        verify(reservations, times(2)).reserveForOrder(eq(event.eventId()), eq(created));
    }

    @Test
    void withTheFlagOnEachMessageWaitsFirstAndIsStillHandled() {
        OrderEventsListener listener =
                new OrderEventsListener(reservations, NO_STEP_DELAY, new ChaosProperties(Duration.ofMillis(300), false));

        long took = timed(() -> listener.on(message));

        assertThat(took).isGreaterThanOrEqualTo(300);
        verify(reservations).reserveForOrder(event.eventId(), created);
    }

    @Test
    void askedToStopItSkipsTheRestOfTheWaitAndKeepsTheFlag() {
        OrderEventsListener listener =
                new OrderEventsListener(reservations, NO_STEP_DELAY, new ChaosProperties(Duration.ofSeconds(10), false));
        Thread.currentThread().interrupt();   // as if the app were shutting down

        long took = timed(() -> listener.on(message));

        assertThat(took).isLessThan(5_000);                          // not the full 10 s
        assertThat(Thread.currentThread().isInterrupted()).isTrue(); // the stop request isn't swallowed
        verify(reservations).reserveForOrder(event.eventId(), created);
    }

    @Test
    void theStepDelayHoldsUpNewOrdersOnly() {
        OrderEventsListener listener = new OrderEventsListener(reservations, new StepDelay(Duration.ofMillis(500)), NO_CHAOS);
        OrderCreated order = new OrderCreated(UUID.randomUUID(), "c-1", List.of(new OrderCreated.Item("SKU-1", 1)));
        EventEnvelope cancelled = EventEnvelope.of(new OrderCancelled(order.orderId(), "TIMEOUT"), "trace-1");
        listener.on(EventJson.write(cancelled));   // the first call loads the JSON classes: not timed

        assertThat(timed(() -> listener.on(EventJson.write(EventEnvelope.of(order, "trace-1"))))).isBetween(400L, 2_000L);
        assertThat(timed(() -> listener.on(EventJson.write(cancelled)))).isLessThan(200);

        verify(reservations).reserveForOrder(any(), eq(order));
        verify(reservations, times(2)).onOrderCancelled(cancelled.eventId(), order.orderId());
    }

    private static long timed(Runnable call) {
        long start = System.nanoTime();
        call.run();
        return Duration.ofNanos(System.nanoTime() - start).toMillis();
    }
}

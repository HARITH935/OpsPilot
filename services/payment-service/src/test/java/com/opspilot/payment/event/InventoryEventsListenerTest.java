package com.opspilot.payment.event;

import com.opspilot.events.EventEnvelope;
import com.opspilot.events.EventJson;
import com.opspilot.events.StockReserved;
import com.opspilot.messaging.consumer.StepDelay;
import com.opspilot.payment.service.PaymentService;
import org.junit.jupiter.api.Test;

import java.math.BigDecimal;
import java.time.Duration;
import java.util.List;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;

// PAYMENT_DELAY_MS: the payment starts only after the delay, and then charges what inventory calculated
class InventoryEventsListenerTest {

    private final PaymentService payments = mock(PaymentService.class);

    @Test
    void theStepDelayHoldsUpThePayment() {
        InventoryEventsListener listener = new InventoryEventsListener(payments, new StepDelay(Duration.ofMillis(300)));
        BigDecimal total = new BigDecimal("89.99");
        EventEnvelope event = EventEnvelope.of(new StockReserved(UUID.randomUUID(),
                List.of(new StockReserved.Item("SKU-1", 1, total)), total), "trace-1");

        long start = System.nanoTime();
        listener.on(EventJson.write(event));
        long took = Duration.ofNanos(System.nanoTime() - start).toMillis();

        assertThat(took).isGreaterThanOrEqualTo(200);   // 300 since the event, which is a little older than `start`
        verify(payments).charge(event.eventId(), event.aggregateId(), total);
    }
}

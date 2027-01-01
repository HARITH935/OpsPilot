package com.opspilot.inventory.event;

import com.opspilot.events.EventEnvelope;
import com.opspilot.events.EventJson;
import com.opspilot.events.OrderCancelled;
import com.opspilot.events.OrderCreated;
import com.opspilot.events.Topics;
import com.opspilot.inventory.config.ChaosProperties;
import com.opspilot.inventory.service.ReservationService;
import com.opspilot.messaging.consumer.StepDelay;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Component;

import java.time.Duration;

// Inventory's part of the order saga (architecture doc B2.3): it reacts to the events order-service sends
@Component
class OrderEventsListener {

    private static final Logger log = LoggerFactory.getLogger(OrderEventsListener.class);

    private final ReservationService reservations;
    private final StepDelay stepDelay;   // RESERVE_DELAY_MS: lets a customer watch the order; zero outside Compose
    private final Duration chaosDelay;   // chaos flag CHAOS_CONSUMER_DELAY_MS (scenario C07); zero = off

    OrderEventsListener(ReservationService reservations, StepDelay stepDelay, ChaosProperties chaos) {
        this.reservations = reservations;
        this.stepDelay = stepDelay;
        this.chaosDelay = chaos.consumerDelay();
        if (!chaosDelay.isZero()) {
            log.warn("CHAOS: every orders.events message waits {} ms before it is handled (CHAOS_CONSUMER_DELAY_MS)",
                    chaosDelay.toMillis());
        }
    }

    // Kafka calls this for each message on orders.events. If it throws, the shared error handler retries the
    // message 3 times and then moves it to orders.events.dlq (MessagingConfiguration).
    @KafkaListener(topics = Topics.ORDERS)
    void on(String message) {
        slowDownIfChaos();
        EventEnvelope event = EventJson.read(message);   // not a valid event: goes to the dead-letter topic at once
        switch (event.payload()) {
            case OrderCreated created -> {
                stepDelay.waitSince(event);
                reservations.reserveForOrder(event.eventId(), created);
            }
            // Same key, so same partition: it arrives after the order's OrderCreated, which order-service sent first
            case OrderCancelled cancelled -> reservations.onOrderCancelled(event.eventId(), cancelled.orderId());
            // OrderConfirmed: the stock was already committed on PaymentCompleted; RefundRequested: for payment
            default -> log.debug("Ignoring {} for order {}", event.eventType(), event.aggregateId());
        }
    }

    // A slow consumer on purpose: messages arrive faster than they are handled, so the consumer group's lag grows
    // and orders wait for their stock, like a real slow dependency would make them
    private void slowDownIfChaos() {
        if (chaosDelay.isZero()) {
            return;
        }
        try {
            Thread.sleep(chaosDelay);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();   // asked to stop: keep the flag set, skip the rest of the wait
        }
    }
}

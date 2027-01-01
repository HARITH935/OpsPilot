package com.opspilot.messaging.consumer;

import com.opspilot.events.EventEnvelope;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;

import java.time.Duration;
import java.time.Instant;

/**
 * saga.step-delay in application.yml: how long this service's step of an order takes at least. 0 unless Docker Compose
 * sets it, where a customer should see an order go from step to step and not jump to "confirmed". The chaos lab and
 * the trained anomaly detector go on seeing the services without it.
 *
 * The time counts from the event that started the step, not from when its turn comes. A listener handles one message
 * after the other: with a plain sleep for each, the 30th order would wait 30 times as long and be cancelled by the
 * saga's timeout. Counted like this, all orders wait side by side.
 */
@ConfigurationProperties(prefix = "saga")
public record StepDelay(@DefaultValue("0ms") Duration stepDelay) {

    private static final Duration LONGEST = Duration.ofSeconds(10);

    public StepDelay {   // checked when the service starts
        if (stepDelay.isNegative() || stepDelay.compareTo(LONGEST) > 0) {
            throw new IllegalArgumentException("saga.step-delay must be 0 to 10 seconds, not " + stepDelay);
        }
    }

    /** Waits for what is left of the delay since the event; not at all if it is already over. */
    public void waitSince(EventEnvelope event) {
        if (stepDelay.isZero()) {
            return;
        }
        Duration left = Duration.between(Instant.now(), event.occurredAt().plus(stepDelay));
        if (left.compareTo(stepDelay) > 0) {
            left = stepDelay;   // the sender's clock is ahead of ours: never more than the delay itself
        }
        if (left.isPositive()) {
            try {
                Thread.sleep(left);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();   // asked to stop: keep the flag set, skip the rest of the wait
            }
        }
    }
}

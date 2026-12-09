package com.opspilot.inventory.config;

import jakarta.validation.constraints.NotNull;
import org.hibernate.validator.constraints.time.DurationMax;
import org.hibernate.validator.constraints.time.DurationMin;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.validation.annotation.Validated;

import java.time.Duration;

/**
 * chaos.* in application.yml: fault flags for the chaos lab (ADR 0018, Phase 7). Off by default. Only the chaos runner
 * (chaos/run.py) turns one on, as an env var on the Deployment, so the change rolls out as a new revision and a
 * rollback undoes it. Checked at startup.
 */
@ConfigurationProperties(prefix = "chaos")
@Validated
public record ChaosProperties(
        // Extra wait before each orders.events message is handled (scenario C07 uses 500 ms). 0 = off. At most 10 s:
        // Kafka drops a consumer that takes longer than 5 min for one batch of up to 500 messages (max.poll.interval.ms)
        @NotNull @DurationMin(millis = 0) @DurationMax(seconds = 10) Duration consumerDelay,
        // A local product cache that leaks memory with every product read (scenario C02, LocalProductCache)
        boolean leakyCache
) {
}

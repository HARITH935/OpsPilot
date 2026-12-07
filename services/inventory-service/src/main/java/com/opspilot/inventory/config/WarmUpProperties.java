package com.opspilot.inventory.config;

import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotNull;
import org.hibernate.validator.constraints.time.DurationMax;
import org.hibernate.validator.constraints.time.DurationMin;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.validation.annotation.Validated;

import java.time.Duration;

/**
 * inventory.warm-up.* in application.yml: the requests the service sends itself before it reports ready (WarmUp).
 * Checked at startup, like ProductCacheProperties.
 */
@ConfigurationProperties(prefix = "inventory.warm-up")
@Validated
public record WarmUpProperties(
        boolean enabled,                                  // false = report ready straight away (the old behaviour)
        @Min(1) @Max(500) int requests,                  // how many requests at most
        // Upper bound on the whole warm-up: a slow or broken dependency can delay "ready" by this much, never more
        @NotNull @DurationMin(seconds = 1) @DurationMax(minutes = 2) Duration maxDuration
) {
}

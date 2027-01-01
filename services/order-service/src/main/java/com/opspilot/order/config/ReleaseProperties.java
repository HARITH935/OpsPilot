package com.opspilot.order.config;

import jakarta.validation.constraints.DecimalMax;
import jakarta.validation.constraints.DecimalMin;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.validation.annotation.Validated;

/**
 * release.* in application.yml: which release of order-service this is (env var RELEASE). Both are this same code; the
 * name decides whether BadRelease adds its bug. It is also the version in every answer, log line and metric.
 * Checked at startup: a misspelt release stops the service instead of quietly being the good one.
 */
@ConfigurationProperties(prefix = "release")
@Validated
public record ReleaseProperties(
        @NotNull @Pattern(regexp = GOOD + "|" + BAD, message = "must be v1 or v2-bad") String name,
        @DecimalMin("0.0") @DecimalMax("1.0") double failRate   // v2-bad only: the share of order requests that fail
) {
    static final String GOOD = "v1";
    static final String BAD = "v2-bad";

    boolean bad() {
        return BAD.equals(name);
    }
}

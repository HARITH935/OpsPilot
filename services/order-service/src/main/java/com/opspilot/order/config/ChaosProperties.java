package com.opspilot.order.config;

import jakarta.validation.constraints.DecimalMax;
import jakarta.validation.constraints.DecimalMin;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.validation.annotation.Validated;

/**
 * chaos.* in application.yml: fault flags for the chaos lab (ADR 0018, Phase 7). Off by default. Only the chaos runner
 * (chaos/run.py) turns one on, as an env var on the Deployment, so the change rolls out as a new revision, like a bad
 * release, and a rollback undoes it. Checked at startup: a rate of 3 is a typo, not a fault.
 */
@ConfigurationProperties(prefix = "chaos")
@Validated
public record ChaosProperties(
        // Share of /api/orders requests answered with 500 (scenario C05 uses 0.3). 0 = off.
        @DecimalMin("0.0") @DecimalMax("1.0") double orderErrorRate,
        // Scenario C03: the repeatable migration R__chaos_missing_index drops idx_orders_status_created_at (ADR 0020).
        // Flyway reads the same setting (spring.flyway.placeholders); this copy is here to be checked and logged.
        boolean missingIndex
) {
}

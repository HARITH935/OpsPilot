package com.opspilot.gateway.filter;

import org.junit.jupiter.api.Test;

import static org.assertj.core.api.Assertions.assertThat;

// Plain unit test: which budget a path belongs to (or none)
class RateLimitFilterTest {

    @Test
    void eachRouteIsNamedAfterItsFirstPathPart() {
        assertThat(RateLimitFilter.routeOf("/api/orders")).isEqualTo("orders");
        assertThat(RateLimitFilter.routeOf("/api/orders/7f1c2a4e-1b2c-4d3e-8f9a-0b1c2d3e4f5a")).isEqualTo("orders");
        assertThat(RateLimitFilter.routeOf("/api/products/SKU-1")).isEqualTo("products");
        assertThat(RateLimitFilter.routeOf("/api/payments")).isEqualTo("payments");
        assertThat(RateLimitFilter.routeOf("/api/incidents/det-e1")).isEqualTo("incidents");
        assertThat(RateLimitFilter.routeOf("/api/chaos/runs")).isEqualTo("chaos");
    }

    @Test
    void theIncidentQueriesHaveTheirOwnBudget() {
        assertThat(RateLimitFilter.routeOf("/graphql")).isEqualTo("graphql");
        assertThat(RateLimitFilter.routeOf("/graphql/extra")).isNull();   // not a route: nothing there to limit
    }

    @Test
    void loginHasItsOwnBudget() {
        assertThat(RateLimitFilter.routeOf("/auth/token")).isEqualTo("login");
        // "Who am I?" and logout are asked often by the Command Center: the normal budget, not login's
        assertThat(RateLimitFilter.routeOf("/auth/me")).isEqualTo("auth");
        assertThat(RateLimitFilter.routeOf("/auth/logout")).isEqualTo("auth");
    }

    @Test
    void anyOtherApiPathSharesOneBudget() {
        assertThat(RateLimitFilter.routeOf("/api/shipments/1")).isEqualTo("other");
        assertThat(RateLimitFilter.routeOf("/api/made-up-" + System.nanoTime())).isEqualTo("other");
        assertThat(RateLimitFilter.routeOf("/api/")).isEqualTo("other");
    }

    @Test
    void healthMetricsAndThePublicKeyAreNotLimited() {
        assertThat(RateLimitFilter.routeOf("/actuator/health/readiness")).isNull();
        assertThat(RateLimitFilter.routeOf("/actuator/prometheus")).isNull();
        assertThat(RateLimitFilter.routeOf("/.well-known/jwks.json")).isNull();
    }
}

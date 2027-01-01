package com.opspilot.order.config;

import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;

import java.util.SplittableRandom;
import java.util.function.DoubleSupplier;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class FailSomeRequestsTest {

    private final MockHttpServletRequest request = new MockHttpServletRequest("GET", "/api/orders");
    private final MockHttpServletResponse response = new MockHttpServletResponse();

    private static FailSomeRequests failing30Percent(DoubleSupplier random) {
        return new FailSomeRequests(0.3, random,
                (request, handler) -> new IllegalStateException(request.getRequestURI() + " in " + handler));
    }

    @Test
    void aNumberBelowTheRateFailsTheRequestWithTheGivenFailure() {
        assertThatThrownBy(() -> failing30Percent(() -> 0.29).preHandle(request, response, "the controller method"))
                .isInstanceOf(IllegalStateException.class)
                .hasMessage("/api/orders in the controller method");
    }

    @Test
    void aNumberAtTheRateOrAboveLetsTheRequestThrough() {
        assertThat(failing30Percent(() -> 0.3).preHandle(request, response, new Object())).isTrue();
        assertThat(failing30Percent(() -> 0.99).preHandle(request, response, new Object())).isTrue();
    }

    @Test
    void aboutThatShareOfManyRequestsFails() {
        SplittableRandom random = new SplittableRandom(42);   // a fixed seed: the same numbers every run
        FailSomeRequests interceptor = failing30Percent(random::nextDouble);
        int failed = 0;
        for (int i = 0; i < 10_000; i++) {
            try {
                interceptor.preHandle(request, response, new Object());
            } catch (IllegalStateException e) {
                failed++;
            }
        }
        assertThat(failed).isBetween(2_800, 3_200);   // 30% of 10,000, give or take chance
    }
}

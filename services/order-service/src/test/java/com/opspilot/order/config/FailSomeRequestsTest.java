package com.opspilot.order.config;

import com.opspilot.order.exception.InjectedFaultException;
import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;

import java.util.SplittableRandom;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class FailSomeRequestsTest {

    private final MockHttpServletRequest request = new MockHttpServletRequest("GET", "/api/orders");
    private final MockHttpServletResponse response = new MockHttpServletResponse();

    @Test
    void aNumberBelowTheRateFailsTheRequest() {
        FailSomeRequests interceptor = new FailSomeRequests(0.3, () -> 0.29);

        assertThatThrownBy(() -> interceptor.preHandle(request, response, new Object()))
                .isInstanceOf(InjectedFaultException.class)
                .hasMessageContaining("CHAOS_ORDER_ERROR_RATE=0.3");
    }

    @Test
    void aNumberAtTheRateOrAboveLetsTheRequestThrough() {
        assertThat(new FailSomeRequests(0.3, () -> 0.3).preHandle(request, response, new Object())).isTrue();
        assertThat(new FailSomeRequests(0.3, () -> 0.99).preHandle(request, response, new Object())).isTrue();
    }

    @Test
    void aboutThatShareOfManyRequestsFails() {
        SplittableRandom random = new SplittableRandom(42);   // a fixed seed: the same numbers every run
        FailSomeRequests interceptor = new FailSomeRequests(0.3, random::nextDouble);
        int failed = 0;
        for (int i = 0; i < 10_000; i++) {
            try {
                interceptor.preHandle(request, response, new Object());
            } catch (InjectedFaultException e) {
                failed++;
            }
        }
        assertThat(failed).isBetween(2_800, 3_200);   // 30% of 10,000, give or take chance
    }
}

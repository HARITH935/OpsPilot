package com.opspilot.order.config;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.web.servlet.HandlerInterceptor;

import java.util.function.BiFunction;
import java.util.function.DoubleSupplier;

/**
 * Fails a share of the requests it sees: for the chaos flag CHAOS_ORDER_ERROR_RATE (ChaosFaults) and for the release
 * v2-bad (BadRelease). It runs before the controller method: a failed request never reaches the service, so no order
 * is created by it and no Idempotency-Key is used up.
 */
final class FailSomeRequests implements HandlerInterceptor {

    private final double rate;
    private final DoubleSupplier random;   // a number in [0, 1); fixed in tests
    private final BiFunction<HttpServletRequest, Object, RuntimeException> failure;   // from the request and its handler

    FailSomeRequests(double rate, DoubleSupplier random,
                     BiFunction<HttpServletRequest, Object, RuntimeException> failure) {
        this.rate = rate;
        this.random = random;
        this.failure = failure;
    }

    @Override
    public boolean preHandle(HttpServletRequest request, HttpServletResponse response, Object handler) {
        if (random.getAsDouble() < rate) {   // rate 0.3: true for 30% of the numbers
            throw failure.apply(request, handler);
        }
        return true;   // go on to the controller
    }
}

package com.opspilot.order.config;

import com.opspilot.order.exception.InjectedFaultException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.web.servlet.HandlerInterceptor;

import java.util.function.DoubleSupplier;

/**
 * Fails a share of the requests it sees (chaos flag CHAOS_ORDER_ERROR_RATE, registered by ChaosFaults). It runs
 * before the controller method: a failed request never reaches the service, so no order is created by it.
 */
final class FailSomeRequests implements HandlerInterceptor {

    private final double rate;
    private final DoubleSupplier random;   // a number in [0, 1); fixed in tests

    FailSomeRequests(double rate, DoubleSupplier random) {
        this.rate = rate;
        this.random = random;
    }

    @Override
    public boolean preHandle(HttpServletRequest request, HttpServletResponse response, Object handler) {
        if (random.getAsDouble() < rate) {   // rate 0.3: true for 30% of the numbers
            throw new InjectedFaultException("CHAOS_ORDER_ERROR_RATE=" + rate);
        }
        return true;   // go on to the controller
    }
}

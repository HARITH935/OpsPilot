package com.opspilot.order.config;

import com.opspilot.order.exception.InjectedFaultException;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Configuration;
import org.springframework.web.servlet.config.annotation.InterceptorRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;

import java.util.concurrent.ThreadLocalRandom;

/**
 * Switches on the chaos flags of order-service (ChaosProperties). With every flag off (the default) it adds nothing.
 *
 * CHAOS_ORDER_ERROR_RATE (scenario C05, "a bad release"): that share of requests to /api/orders fails with 500. It
 * works as an MVC interceptor, so it runs after Spring has matched the request to its controller method:
 * - the failure goes through GlobalExceptionHandler like a real bug (logged, a ProblemDetail, no internals);
 * - the metrics keep the route (uri="/api/orders/{id}"), so dashboards show where the errors are;
 * - /actuator is never touched, so the probes stay green and Kubernetes keeps the faulty pods running, which is what
 *   makes this a rollback case and not a crash loop.
 *
 * CHAOS_MISSING_INDEX (scenario C03, "a migration drops an index"): the work is done by Flyway at startup
 * (R__chaos_missing_index.sql, ADR 0020); here it is only announced, so the log says why the database got slow.
 */
@Configuration
@EnableConfigurationProperties(ChaosProperties.class)   // also in @WebMvcTest slices, which skip the properties scan
class ChaosFaults implements WebMvcConfigurer {

    private static final Logger log = LoggerFactory.getLogger(ChaosFaults.class);

    private final ChaosProperties chaos;

    ChaosFaults(ChaosProperties chaos) {
        this.chaos = chaos;
        if (chaos.missingIndex()) {
            log.warn("CHAOS: the index idx_orders_status_created_at is dropped (CHAOS_MISSING_INDEX=true)");
        }
    }

    @Override
    public void addInterceptors(InterceptorRegistry registry) {   // called once, when Spring MVC starts
        double rate = chaos.orderErrorRate();
        if (rate > 0) {
            log.warn("CHAOS: {}% of /api/orders requests fail with 500 (CHAOS_ORDER_ERROR_RATE={})",
                    Math.round(rate * 100), rate);
            // ThreadLocalRandom: one generator per request thread, no locking between them
            registry.addInterceptor(new FailSomeRequests(rate, () -> ThreadLocalRandom.current().nextDouble(),
                            (request, handler) -> new InjectedFaultException("CHAOS_ORDER_ERROR_RATE=" + rate)))
                    .addPathPatterns("/api/orders", "/api/orders/**");
        }
    }
}

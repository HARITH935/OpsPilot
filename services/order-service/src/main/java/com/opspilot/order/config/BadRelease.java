package com.opspilot.order.config;

import com.opspilot.order.exception.BadReleaseException;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Configuration;
import org.springframework.web.method.HandlerMethod;
import org.springframework.web.servlet.HandlerMapping;
import org.springframework.web.servlet.config.annotation.InterceptorRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;

import java.util.concurrent.ThreadLocalRandom;

/**
 * The bad release of the shop's story (ADR 0048): with RELEASE=v2-bad, about 3 in 10 requests to /api/orders fail with
 * 500, until RELEASE=v1 is back. `make bad-release` and `make rollback` restart the service with the one or the other;
 * nothing that can be called over HTTP changes it.
 *
 * It fails requests the same way as the chaos flag of scenario C05 (ChaosFaults, FailSomeRequests), but answers under
 * a name of its own, ORDER_SERVICE_ERROR. The chaos lab keeps the flag: its alarms and its AI were measured with it.
 */
@Configuration
@EnableConfigurationProperties(ReleaseProperties.class)   // also in @WebMvcTest slices, which skip the properties scan
class BadRelease implements WebMvcConfigurer {

    private static final Logger log = LoggerFactory.getLogger(BadRelease.class);

    private final ReleaseProperties release;

    BadRelease(ReleaseProperties release) {
        this.release = release;
    }

    @Override
    public void addInterceptors(InterceptorRegistry registry) {
        if (release.bad()) {
            log.warn("Release {}: {}% of /api/orders requests fail with 500 (FAULT_FAIL_RATE={})",
                    release.name(), Math.round(release.failRate() * 100), release.failRate());
            registry.addInterceptor(new FailSomeRequests(release.failRate(), () -> ThreadLocalRandom.current().nextDouble(),
                            (request, handler) -> new BadReleaseException(release.name(), request.getMethod(),
                                    // the route, "/api/orders/{id}", and not the address with the number in it
                                    String.valueOf(request.getAttribute(HandlerMapping.BEST_MATCHING_PATTERN_ATTRIBUTE)),
                                    name(handler))))
                    .addPathPatterns("/api/orders", "/api/orders/**");
        }
    }

    // "OrderController.getOrder": the method that would have answered
    private static String name(Object handler) {
        return handler instanceof HandlerMethod method
                ? method.getBeanType().getSimpleName() + "." + method.getMethod().getName()
                : handler.getClass().getSimpleName();
    }
}

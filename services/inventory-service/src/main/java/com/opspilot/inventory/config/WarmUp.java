package com.opspilot.inventory.config;

import com.opspilot.inventory.dto.PageResponse;
import com.opspilot.inventory.dto.ProductResponse;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.core.ParameterizedTypeReference;
import org.springframework.core.env.Environment;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

import java.net.http.HttpClient;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;

/**
 * Sends the service's own read requests to itself before it reports ready (known gap 10 in docs/PROGRESS.md).
 *
 * A fresh JVM is slow on its first requests: classes load, Jackson builds its serializers, Hibernate its query plans,
 * the first database and Redis connections open. Kubernetes sends traffic as soon as readiness is UP, so a new pod's
 * first customers waited 2+ s and got 504 from the gateway. Spring Boot reports readiness UP only after every
 * ApplicationRunner has finished, so these requests are answered while the pod still gets no traffic.
 *
 * Never stops the service: a failed request is counted and logged, and the whole run ends after maxDuration.
 */
@Component
public class WarmUp implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(WarmUp.class);
    private static final ParameterizedTypeReference<PageResponse<ProductResponse>> PRODUCT_PAGE =
            new ParameterizedTypeReference<>() { };

    private final WarmUpProperties properties;
    private final Environment environment;

    public WarmUp(WarmUpProperties properties, Environment environment) {
        this.properties = properties;
        this.environment = environment;
    }

    /** What a warm-up did: answered requests, failed ones, and how long it took. */
    public record Result(int answered, int failed, Duration took) { }

    @Override
    public void run(ApplicationArguments args) {
        // Set by Spring Boot once Tomcat listens; missing in tests without a real port (MockMvc): nothing to call then
        Integer port = environment.getProperty("local.server.port", Integer.class);
        if (!properties.enabled() || port == null) {
            log.info("Warm-up skipped (enabled={}, port={})", properties.enabled(), port);
            return;
        }
        Result result = warmUp("http://localhost:" + port, properties.requests(), properties.maxDuration());
        log.info("Warm-up: {} requests answered, {} failed, in {} ms",
                result.answered(), result.failed(), result.took().toMillis());
    }

    /**
     * Alternates GET /api/products and GET /api/products/{sku} (the SKUs from the list), the two calls customers make.
     * Static and without Spring, so the unit test can point it at a fake server.
     */
    static Result warmUp(String baseUrl, int requests, Duration maxDuration) {
        long start = System.nanoTime();
        long deadline = start + maxDuration.toNanos();
        RestClient client = client(baseUrl);
        List<String> skus = new ArrayList<>();
        int answered = 0;
        int failed = 0;

        for (int i = 0; i < requests && System.nanoTime() < deadline; i++) {
            try {
                if (i % 2 == 0 || skus.isEmpty()) {
                    PageResponse<ProductResponse> page = client.get().uri("/api/products?size=20")
                            .retrieve().body(PRODUCT_PAGE);
                    if (skus.isEmpty() && page != null) {
                        page.content().forEach(product -> skus.add(product.sku()));
                    }
                } else {
                    String sku = skus.get(i / 2 % skus.size());   // a different product each time
                    client.get().uri("/api/products/{sku}", sku).retrieve().toBodilessEntity();
                }
                answered++;
            } catch (RestClientException e) {   // an error answer or no answer: count it, go on
                failed++;
                log.debug("Warm-up request {} failed: {}", i + 1, e.getMessage());
            }
        }
        return new Result(answered, failed, Duration.ofNanos(System.nanoTime() - start));
    }

    private static RestClient client(String baseUrl) {
        HttpClient http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(1)).build();
        JdkClientHttpRequestFactory factory = new JdkClientHttpRequestFactory(http);
        factory.setReadTimeout(Duration.ofSeconds(2));   // one stuck request can't use up the whole budget
        return RestClient.builder().baseUrl(baseUrl).requestFactory(factory).build();
    }
}

package com.opspilot.payment.config;

import com.opspilot.payment.dto.PageResponse;
import com.opspilot.payment.dto.PaymentResponse;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.core.ParameterizedTypeReference;
import org.springframework.core.env.Environment;
import org.springframework.http.HttpStatusCode;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

import java.net.http.HttpClient;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

/**
 * Sends the service's own read requests to itself before it reports ready (step 4.8, as in inventory-service).
 *
 * A fresh JVM is slow on its first requests (classes, Jackson, Hibernate, the first database connections), and
 * Kubernetes sends traffic as soon as readiness is UP. Spring Boot reports readiness UP only after every
 * ApplicationRunner has finished, so these requests are answered while the pod still gets no traffic.
 * Payments themselves are made from Kafka events, not HTTP: only the read API is warmed up here.
 *
 * A 4xx answer counts as answered (a 404 is expected while there are no payments); a 5xx or no answer as failed.
 * Never stops the service.
 */
@Component
public class WarmUp implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(WarmUp.class);
    private static final ParameterizedTypeReference<PageResponse<PaymentResponse>> PAYMENT_PAGE =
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
     * Alternates GET /api/payments and GET /api/payments/{id} (ids from the list; a random one → 404 while there are
     * none). Static and without Spring, so the unit test can point it at a fake server.
     */
    static Result warmUp(String baseUrl, int requests, Duration maxDuration) {
        long start = System.nanoTime();
        long deadline = start + maxDuration.toNanos();
        RestClient client = client(baseUrl);
        List<UUID> ids = new ArrayList<>();
        int answered = 0;
        int failed = 0;

        for (int i = 0; i < requests && System.nanoTime() < deadline; i++) {
            try {
                if (i % 2 == 0) {
                    PageResponse<PaymentResponse> page = client.get().uri("/api/payments?size=20")
                            .retrieve().body(PAYMENT_PAGE);
                    if (ids.isEmpty() && page != null) {
                        page.content().forEach(payment -> ids.add(payment.id()));
                    }
                } else {
                    UUID id = ids.isEmpty() ? UUID.randomUUID() : ids.get(i / 2 % ids.size());
                    client.get().uri("/api/payments/{id}", id)
                            .retrieve().onStatus(HttpStatusCode::is4xxClientError, (request, response) -> { })
                            .toBodilessEntity();
                }
                answered++;
            } catch (RestClientException e) {   // a 5xx or no answer: count it, go on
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

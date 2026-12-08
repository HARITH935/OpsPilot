package com.opspilot.order.config;

import com.opspilot.order.dto.OrderSummaryResponse;
import com.opspilot.order.dto.PageResponse;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.core.ParameterizedTypeReference;
import org.springframework.core.env.Environment;
import org.springframework.http.HttpStatusCode;
import org.springframework.http.MediaType;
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
 * Sends the service's own requests to itself before it reports ready (step 4.8, as in inventory-service).
 *
 * A fresh JVM is slow on its first requests (classes, Jackson, Hibernate, the first database connections), and
 * Kubernetes sends traffic as soon as readiness is UP. Spring Boot reports readiness UP only after every
 * ApplicationRunner has finished, so these requests are answered while the pod still gets no traffic.
 *
 * Customers create orders, but a warm-up must never create one: it POSTs an order without items, which validation
 * rejects with 400 before anything is stored. Reading the JSON and validating it is still warmed up.
 * A 4xx answer counts as answered (expected here); a 5xx or no answer as failed. Never stops the service.
 */
@Component
public class WarmUp implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(WarmUp.class);
    private static final ParameterizedTypeReference<PageResponse<OrderSummaryResponse>> ORDER_PAGE =
            new ParameterizedTypeReference<>() { };
    // Invalid on purpose (@NotEmpty items): rejected with 400 before the service layer, so no order and no event
    static final String ORDER_WITHOUT_ITEMS = "{\"customerId\":\"warm-up\",\"items\":[]}";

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
     * Cycles GET /api/orders, GET /api/orders/{id} (ids from the list; a random one → 404 while there are none) and
     * the POST without items. Static and without Spring, so the unit test can point it at a fake server.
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
                switch (i % 3) {
                    case 0 -> {
                        PageResponse<OrderSummaryResponse> page = client.get().uri("/api/orders?size=20")
                                .retrieve().body(ORDER_PAGE);
                        if (ids.isEmpty() && page != null) {
                            page.content().forEach(order -> ids.add(order.id()));
                        }
                    }
                    case 1 -> {
                        UUID id = ids.isEmpty() ? UUID.randomUUID() : ids.get(i / 3 % ids.size());
                        client.get().uri("/api/orders/{id}", id)
                                .retrieve().onStatus(HttpStatusCode::is4xxClientError, (request, response) -> { })
                                .toBodilessEntity();
                    }
                    default -> client.post().uri("/api/orders").contentType(MediaType.APPLICATION_JSON)
                            .body(ORDER_WITHOUT_ITEMS)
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

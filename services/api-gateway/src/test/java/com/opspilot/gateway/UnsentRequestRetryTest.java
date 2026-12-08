package com.opspilot.gateway;

import io.github.resilience4j.retry.RetryRegistry;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.MediaType;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.web.servlet.MockMvc;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.net.ServerSocket;
import java.util.concurrent.atomic.AtomicReference;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

// ADR 0017 through the real gateway: a POST whose connection is refused is sent again, and arrives whole. The orders
// route points at a port nobody listens on; the order service "starts" there at the first retry, the way a pod that
// wasn't accepting connections a moment ago is back.
@SpringBootTest(properties = {"gateway.resilience.retry.first-wait=10ms", "gateway.rate-limit.enabled=false"})
@AutoConfigureMockMvc
class UnsentRequestRetryTest {

    private static final int ORDERS_PORT = freePort();
    private static final AtomicReference<FakeService> orders = new AtomicReference<>();

    @DynamicPropertySource
    static void serviceUrls(DynamicPropertyRegistry registry) {
        registry.add("ORDER_SERVICE_URL", () -> "http://localhost:" + ORDERS_PORT);
    }

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private RetryRegistry retries;

    @AfterAll
    static void stop() {
        if (orders.get() != null) {
            orders.get().close();
        }
    }

    @Test
    void aRefusedPostIsSentAgainAndArrivesWhole() throws Exception {
        // Before the first retry (i.e. after the first attempt was refused), the service comes up
        retries.retry("orders-unsent").getEventPublisher()
                .onRetry(event -> orders.compareAndSet(null, FakeService.start(ORDERS_PORT)));
        String order = "{\"customerId\":\"c-42\",\"items\":[{\"sku\":\"SKU-1\",\"qty\":2}]}";
        orders.set(null);

        mockMvc.perform(post("/api/orders").contentType(MediaType.APPLICATION_JSON).content(order))
                .andExpect(status().isOk());   // FakeService's default answer: the retry got through

        FakeService service = orders.get();
        assertThat(service).as("the service was started by the retry").isNotNull();
        assertThat(service.received()).hasSize(1);   // the refused attempt never arrived: exactly one order
        assertThat(service.lastReceived().method()).isEqualTo("POST");
        assertThat(service.lastReceived().body()).isEqualTo(order);   // the body wasn't used up by the first attempt
    }

    private static int freePort() {
        try (ServerSocket socket = new ServerSocket(0)) {   // free a moment ago; nobody listens on it until the retry
            return socket.getLocalPort();
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
    }
}

package com.opspilot.gateway;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.mock.web.MockHttpServletResponse;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.ResultActions;

import java.util.Map;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

// The two headers of every answer and the two fields of every error, through the real gateway. Orders goes to a fake
// service, payments to one that is stopped. No rate limit, so this test needs no Redis.
@SpringBootTest(properties = {"gateway.rate-limit.enabled=false", "gateway.resilience.retry.first-wait=10ms"})
@AutoConfigureMockMvc
class RequestNumberTest {

    private static final FakeService orders = FakeService.start();
    private static final String STOPPED = stoppedServiceUrl();

    @DynamicPropertySource
    static void serviceUrls(DynamicPropertyRegistry registry) {
        registry.add("ORDER_SERVICE_URL", orders::url);
        registry.add("PAYMENT_SERVICE_URL", () -> STOPPED);
    }

    @Autowired
    private MockMvc mockMvc;

    @BeforeEach
    void reset() {
        orders.reset();
    }

    @AfterAll
    static void stop() {
        orders.close();
    }

    @Test
    void everyRequestGetsItsOwnNumberAndTheServiceIsToldTheSame() throws Exception {
        String first = numberOf(mockMvc.perform(get("/api/orders")));
        assertThat(orders.lastReceived().headers().get("x-request-id")).containsExactly(first);

        String second = numberOf(mockMvc.perform(get("/api/orders")));
        assertThat(second).isNotEqualTo(first);
    }

    @Test
    void aNumberFromTheClientIsReplaced() throws Exception {
        String number = numberOf(mockMvc.perform(get("/api/orders").header("x-request-id", "my own\tnumber")));

        assertThat(orders.lastReceived().headers().get("x-request-id")).containsExactly(number);
    }

    @Test
    void theVersionIsTheServicesIfAServiceAnswered() throws Exception {
        orders.answer(200, "{}", Map.of("X-Service-Version", "v2-bad"));
        mockMvc.perform(get("/api/orders")).andExpect(header().stringValues("X-Service-Version", "v2-bad"));   // only one

        mockMvc.perform(get("/api/unknown")).andExpect(header().stringValues("X-Service-Version", "gateway-1.0.0"));
    }

    @Test
    void theGatewaysOwnErrorsHaveACodeAndTheNumber() throws Exception {
        expectError(mockMvc.perform(get("/api/unknown")), 404, "NOT_FOUND");            // Spring's own answer
        expectError(mockMvc.perform(get("/auth/me")), 401, "UNAUTHORIZED");             // Spring Security's
        expectError(mockMvc.perform(get("/api/payments")), 503, "SERVICE_UNAVAILABLE")   // our handler's
                .andExpect(header().string("Retry-After", "2"));
    }

    private static ResultActions expectError(ResultActions answer, int status, String code) throws Exception {
        return answer.andExpect(status().is(status))
                .andExpect(jsonPath("$.status").value(status))
                .andExpect(jsonPath("$.code").value(code))
                .andExpect(jsonPath("$.requestId").value(numberOf(answer)));
    }

    @Test
    void aServiceThatSaysWhenToComeBackIsNotAskedAgainBeforeThat() throws Exception {
        orders.answer(503, "{}", Map.of("Retry-After", "2"));
        mockMvc.perform(get("/api/orders"))
                .andExpect(status().isServiceUnavailable())
                .andExpect(header().string("Retry-After", "2"));
        assertThat(orders.received()).hasSize(1);

        orders.reset();
        orders.answer(503, "{}", Map.of());   // without the header: retried as before
        mockMvc.perform(get("/api/orders")).andExpect(status().isServiceUnavailable());
        assertThat(orders.received()).hasSize(4);
    }

    // The answer's number; fails if there is none, more than one, or something that is not a UUID
    private static String numberOf(ResultActions answer) {
        MockHttpServletResponse response = answer.andReturn().getResponse();
        assertThat(response.getHeaders("X-Request-Id")).hasSize(1);
        return UUID.fromString(response.getHeader("X-Request-Id")).toString();
    }

    // A fake service that was started (so the port was free) and stopped again: connections are now refused
    private static String stoppedServiceUrl() {
        FakeService service = FakeService.start();
        service.close();
        return service.url();
    }
}

package com.opspilot.order.controller;

import ch.qos.logback.classic.Level;
import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;
import com.opspilot.order.exception.GlobalExceptionHandler;
import com.opspilot.order.service.OrderService;
import org.junit.jupiter.api.Test;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest;
import org.springframework.http.MediaType;
import org.springframework.test.context.TestPropertySource;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.request.MockHttpServletRequestBuilder;

import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

// The release v2-bad, here failing every order request instead of 3 in 10
@WebMvcTest(OrderController.class)
@TestPropertySource(properties = {"RELEASE=v2-bad", "FAULT_FAIL_RATE=1.0"})
class OrderControllerBadReleaseTest {

    @Autowired
    private MockMvc mockMvc;

    @MockitoBean
    private OrderService orderService;

    @Test
    void everyKindOfOrderRequestFailsUnderItsOwnCodeAndNeverReachesTheService() throws Exception {
        expectBadRelease(post("/api/orders").contentType(MediaType.APPLICATION_JSON)
                .content("{\"customerId\": \"c-1\", \"items\": [{\"sku\": \"SKU-1\", \"qty\": 2}]}"));
        expectBadRelease(get("/api/orders/{id}", UUID.randomUUID()));
        expectBadRelease(get("/api/orders"));

        verifyNoInteractions(orderService);   // no order, and no Idempotency-Key used up: a retry is safe
    }

    private void expectBadRelease(MockHttpServletRequestBuilder request) throws Exception {
        mockMvc.perform(request)
                .andExpect(status().isInternalServerError())
                .andExpect(content().contentType(MediaType.APPLICATION_PROBLEM_JSON))
                .andExpect(header().string("X-Service-Version", "v2-bad"))
                .andExpect(jsonPath("$.code").value("ORDER_SERVICE_ERROR"))
                .andExpect(jsonPath("$.detail").value("Order service failed to handle the request"));
    }

    @Test
    void eachFailureIsOneErrorLineWithReleaseCodeAndRoute() throws Exception {
        Logger logger = (Logger) LoggerFactory.getLogger(GlobalExceptionHandler.class);
        ListAppender<ILoggingEvent> log = new ListAppender<>();   // collects the lines instead of printing them
        log.start();
        logger.addAppender(log);
        try {
            mockMvc.perform(get("/api/orders/{id}", UUID.randomUUID()));
        } finally {
            logger.detachAppender(log);
        }

        assertThat(log.list).singleElement().satisfies(line -> {
            assertThat(line.getLevel()).isEqualTo(Level.ERROR);
            assertThat(line.getFormattedMessage()).isEqualTo("OrderController.getOrder failed to handle the request "
                    + "(GET /api/orders/{id}): release=v2-bad error_code=ORDER_SERVICE_ERROR");   // the route, no number
            assertThat(line.getKeyValuePairs()).extracting(field -> field.key + "=" + field.value)   // JSON logs: fields
                    .containsExactly("release=v2-bad", "error_code=ORDER_SERVICE_ERROR", "route=GET /api/orders/{id}");
            assertThat(line.getThrowableProxy()).isNull();   // no stack trace
        });
    }
}

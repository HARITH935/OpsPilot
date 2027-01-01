package com.opspilot.order.controller;

import com.opspilot.order.service.OrderService;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest;
import org.springframework.http.MediaType;
import org.springframework.test.context.TestPropertySource;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;

import java.util.UUID;

import static org.mockito.Mockito.verifyNoInteractions;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

// The chaos flag CHAOS_ORDER_ERROR_RATE (scenario C05) at 100%: every order request fails like a real bug would,
// as a ProblemDetail without internals, and never reaches the service. (At 0%, OrderControllerTest is unchanged.)
@WebMvcTest(OrderController.class)
@TestPropertySource(properties = "chaos.order-error-rate=1.0")
class OrderControllerChaosTest {

    @Autowired
    private MockMvc mockMvc;

    @MockitoBean
    private OrderService orderService;

    @Test
    void everyOrderRequestFailsWith500AndNeverReachesTheService() throws Exception {
        mockMvc.perform(post("/api/orders").contentType(MediaType.APPLICATION_JSON)
                        .content("{\"customerId\": \"c-1\", \"items\": [{\"sku\": \"SKU-1\", \"qty\": 2}]}"))
                .andExpect(status().isInternalServerError())
                .andExpect(content().contentType(MediaType.APPLICATION_PROBLEM_JSON))
                .andExpect(jsonPath("$.detail").value("Unexpected error"))   // no hint of the flag for clients
                .andExpect(jsonPath("$.code").value("INTERNAL_ERROR"));      // and not v2-bad's ORDER_SERVICE_ERROR
        mockMvc.perform(get("/api/orders/{id}", UUID.randomUUID())).andExpect(status().isInternalServerError());
        mockMvc.perform(get("/api/orders")).andExpect(status().isInternalServerError());

        verifyNoInteractions(orderService);   // a failed request created nothing
    }
}

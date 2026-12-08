package com.opspilot.order;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.availability.ApplicationAvailability;
import org.springframework.boot.availability.ReadinessState;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Import;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.web.filter.OncePerRequestFilter;

import java.io.IOException;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;

import static org.assertj.core.api.Assertions.assertThat;

// The real service on a real port (WarmUp needs one), with Postgres and Kafka: the warm-up requests reach the
// service while it still refuses traffic, i.e. before Kubernetes' readiness probe would let customers in
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = {"order.warm-up.requests=30", "order.warm-up.max-duration=30s"})
@Import({TestcontainersConfiguration.class, KafkaTestcontainersConfiguration.class})
class WarmUpBeforeReadyTest {

    // The readiness state at the moment each /api/orders request arrived (filled during startup)
    private static final List<ReadinessState> STATES_SEEN = new CopyOnWriteArrayList<>();

    @TestConfiguration
    static class RecordReadiness {
        @Bean
        OncePerRequestFilter readinessRecorder(ApplicationAvailability availability) {   // runs before the controller
            return new OncePerRequestFilter() {
                @Override
                protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response,
                                                FilterChain chain) throws ServletException, IOException {
                    if (request.getRequestURI().startsWith("/api/orders")) {
                        STATES_SEEN.add(availability.getReadinessState());
                    }
                    chain.doFilter(request, response);
                }
            };
        }
    }

    @Autowired
    private ApplicationAvailability availability;

    @Autowired
    private JdbcTemplate jdbc;

    @Test
    void warmUpRequestsArriveBeforeTheServiceIsReady() {
        assertThat(STATES_SEEN).hasSize(30)   // every warm-up request reached the service …
                .containsOnly(ReadinessState.REFUSING_TRAFFIC);   // … while it was still not ready
        assertThat(availability.getReadinessState()).isEqualTo(ReadinessState.ACCEPTING_TRAFFIC);   // and then it was
    }

    @Test
    void warmUpNeverCreatesAnOrder() {
        // 10 of the 30 were POSTs of an order without items: validation must have rejected every one (no order, so
        // no OrderCreated in the outbox either: both are written in the same transaction)
        Integer created = jdbc.queryForObject("SELECT count(*) FROM orders WHERE customer_id = 'warm-up'", Integer.class);
        assertThat(created).isZero();
    }
}

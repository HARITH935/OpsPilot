package com.opspilot.inventory;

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
import org.springframework.web.filter.OncePerRequestFilter;

import java.io.IOException;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;

import static org.assertj.core.api.Assertions.assertThat;

// The real service on a real port (WarmUp needs one), with Postgres, Kafka and Redis: the warm-up requests reach the
// service while it still refuses traffic, i.e. before Kubernetes' readiness probe would let customers in
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = {"inventory.warm-up.requests=30", "inventory.warm-up.max-duration=30s"})
@Import({TestcontainersConfiguration.class, KafkaTestcontainersConfiguration.class, RedisTestcontainersConfiguration.class})
class WarmUpBeforeReadyTest {

    // The readiness state at the moment each /api/products request arrived (filled during startup)
    private static final List<ReadinessState> STATES_SEEN = new CopyOnWriteArrayList<>();

    @TestConfiguration
    static class RecordReadiness {
        @Bean
        OncePerRequestFilter readinessRecorder(ApplicationAvailability availability) {   // runs before the controller
            return new OncePerRequestFilter() {
                @Override
                protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response,
                                                FilterChain chain) throws ServletException, IOException {
                    if (request.getRequestURI().startsWith("/api/products")) {
                        STATES_SEEN.add(availability.getReadinessState());
                    }
                    chain.doFilter(request, response);
                }
            };
        }
    }

    @Autowired
    private ApplicationAvailability availability;

    @Test
    void warmUpRequestsArriveBeforeTheServiceIsReady() {
        assertThat(STATES_SEEN).hasSize(30)   // every warm-up request reached the service …
                .containsOnly(ReadinessState.REFUSING_TRAFFIC);   // … while it was still not ready
        assertThat(availability.getReadinessState()).isEqualTo(ReadinessState.ACCEPTING_TRAFFIC);   // and then it was
    }
}

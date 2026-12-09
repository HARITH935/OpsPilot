package com.opspilot.order.repository;

import com.opspilot.order.TestcontainersConfiguration;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.data.jpa.test.autoconfigure.DataJpaTest;
import org.springframework.boot.jpa.test.autoconfigure.TestEntityManager;
import org.springframework.context.annotation.Import;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * The other half of ChaosMigrationsTest: that Spring really hands the two env vars to Flyway
 * (spring.flyway.placeholders in application.yml). Started the way a pod starts, with the settings a chaos scenario sets;
 * Flyway runs before the test, against a real Postgres.
 */
@DataJpaTest(properties = {
        "CHAOS_MISSING_INDEX=true",   // what chaos/run.py sets on the Deployment (C03)
        "ORDER_HISTORY_SEED=5"        // what the chaos cluster sets (ADR 0020)
})
@Import(TestcontainersConfiguration.class)
class ChaosMigrationSettingsTest {

    @Autowired
    private TestEntityManager entityManager;

    @Test
    void theEnvVarsReachTheMigrations() {
        assertThat(count("SELECT count(*) FROM pg_indexes WHERE indexname = 'idx_orders_status_created_at'")).isZero();
        assertThat(count("SELECT count(*) FROM orders WHERE customer_id = 'history-seed'")).isEqualTo(5);
    }

    private long count(String sql) {
        return ((Number) entityManager.getEntityManager().createNativeQuery(sql).getSingleResult()).longValue();
    }
}

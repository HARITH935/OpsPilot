package com.opspilot.order.repository;

import org.flywaydb.core.Flyway;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.testcontainers.postgresql.PostgreSQLContainer;
import org.testcontainers.utility.DockerImageName;

import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Statement;
import java.util.Map;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

/**
 * The repeatable migrations of ADR 0020 against a real Postgres, run the way a rollout runs them: Flyway with one set of
 * settings (a new revision), then with the old ones again (a rollback). No Spring here: just Flyway, as at startup.
 */
class ChaosMigrationsTest {

    private static final PostgreSQLContainer postgres =
            new PostgreSQLContainer(DockerImageName.parse("postgres:16.15-alpine"));   // as TestcontainersConfiguration

    @BeforeAll
    static void start() {
        postgres.start();
    }

    @AfterAll
    static void stop() {
        postgres.stop();
    }

    @BeforeEach
    void emptyDatabase() {
        flyway("0", "false").clean();   // each test starts from nothing
    }

    @Test
    void theFlagDropsTheIndexAndARollbackPutsItBack() throws SQLException {
        flyway("0", "false").migrate();
        assertThat(indexExists()).isTrue();             // V1 made it; the repeatable leaves it alone

        flyway("0", "true").migrate();                  // the new revision with CHAOS_MISSING_INDEX=true
        assertThat(indexExists()).isFalse();

        flyway("0", "false").migrate();                 // the rollback: the flag's old value
        assertThat(indexExists()).isTrue();
    }

    @Test
    void theSameWordsAsSpringTurnItOn() throws SQLException {
        flyway("0", "false").migrate();
        flyway("0", "YES").migrate();                   // Spring reads yes / on / 1 / true as true; so must the SQL
        assertThat(indexExists()).isFalse();
    }

    @Test
    void theHistoryIsAddedReplacedAndRemoved() throws SQLException {
        flyway("25", "false").migrate();
        assertThat(count("customer_id = 'history-seed'")).isEqualTo(25);
        assertThat(count("customer_id = 'history-seed' AND status = 'CANCELLED'")).isEqualTo(2);   // n = 10 and 20

        flyway("40", "false").migrate();                // a new number replaces the old seed, it doesn't add to it
        assertThat(count("customer_id = 'history-seed'")).isEqualTo(40);
        // ANALYZE at its end: the planner's estimate of the table's size is already the new one (-1 = never looked)
        assertThat(query("SELECT reltuples::bigint FROM pg_class WHERE relname = 'orders'")).isEqualTo(40);

        flyway("0", "false").migrate();
        assertThat(count("customer_id = 'history-seed'")).isZero();
    }

    @Test
    void theHistoryLeavesRealOrdersAlone() throws SQLException {
        flyway("0", "false").migrate();
        execute("INSERT INTO orders (id, customer_id, status, version, created_at, updated_at) "
                + "VALUES (gen_random_uuid(), 'customer-1', 'PENDING', 0, now(), now())");

        flyway("10", "false").migrate();
        flyway("0", "false").migrate();

        assertThat(count("customer_id = 'customer-1'")).isEqualTo(1);
    }

    @Test
    void anImpossibleHistoryStopsTheMigration() {
        flyway("0", "false").migrate();
        assertThatThrownBy(() -> flyway("2000000", "false").migrate())
                .hasStackTraceContaining("ORDER_HISTORY_SEED must be 0 to 1000000");
        assertThatThrownBy(() -> flyway("lots", "false").migrate())   // not a number at all
                .hasStackTraceContaining("lots");
    }

    // ── helpers ──────────────────────────────────────────────────────────────────────────────────────────────────

    /** Flyway as order-service configures it, with the two settings that spring.flyway.placeholders passes on. */
    private static Flyway flyway(String historySeed, String missingIndex) {
        return Flyway.configure()
                .dataSource(postgres.getJdbcUrl(), postgres.getUsername(), postgres.getPassword())
                .locations("classpath:db/migration")
                .placeholders(Map.of("order-history-seed", historySeed, "chaos-missing-index", missingIndex))
                .cleanDisabled(false)   // clean() wipes the schema: allowed in this throwaway container only
                .load();
    }

    private static boolean indexExists() throws SQLException {
        return query("SELECT count(*) FROM pg_indexes WHERE indexname = 'idx_orders_status_created_at'") == 1;
    }

    private static long count(String where) throws SQLException {
        return query("SELECT count(*) FROM orders WHERE " + where);
    }

    private static long query(String sql) throws SQLException {
        try (Connection connection = connect(); Statement statement = connection.createStatement();
             ResultSet result = statement.executeQuery(sql)) {
            result.next();
            return result.getLong(1);
        }
    }

    private static void execute(String sql) throws SQLException {
        try (Connection connection = connect(); Statement statement = connection.createStatement()) {
            statement.execute(sql);
        }
    }

    private static Connection connect() throws SQLException {
        return DriverManager.getConnection(postgres.getJdbcUrl(), postgres.getUsername(), postgres.getPassword());
    }
}

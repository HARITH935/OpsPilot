package com.opspilot.inventory.repository;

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
 * The repeatable migration R__lab_stock.sql (ADR 0021, addendum) against a real Postgres, run the way a rollout runs it:
 * Flyway with one LAB_STOCK, then with another. No Spring here: just Flyway, as at startup.
 */
class LabStockMigrationTest {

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
        flyway("0").clean();   // each test starts from nothing
    }

    @Test
    void zeroLeavesTheSeedAlone() throws SQLException {
        flyway("0").migrate();

        assertThat(stock("SKU-1")).isEqualTo(500);
        assertThat(stock("SKU-9")).isEqualTo(100);
        assertThat(stock("SKU-10")).isEqualTo(3);
        assertThat(query("SELECT sum(version) FROM products")).isZero();   // not even touched
    }

    @Test
    void aNumberFillsEveryProductButTheOutOfStockDemo() throws SQLException {
        flyway("0").migrate();
        flyway("1000000").migrate();                     // the new revision with LAB_STOCK=1000000

        assertThat(query("SELECT count(*) FROM products WHERE stock = 1000000")).isEqualTo(9);   // SKU-1 … SKU-9
        assertThat(stock("SKU-10")).isEqualTo(3);
        assertThat(query("SELECT version FROM products WHERE sku = 'SKU-1'")).isEqualTo(1);   // optimistic locking sees it
    }

    @Test
    void itOnlyEverRaisesStock() throws SQLException {
        flyway("0").migrate();
        execute("UPDATE products SET stock = 5000 WHERE sku = 'SKU-2'");   // already more than the lab asks for

        flyway("1000").migrate();
        assertThat(stock("SKU-1")).isEqualTo(1000);
        assertThat(stock("SKU-2")).isEqualTo(5000);
        assertThat(query("SELECT version FROM products WHERE sku = 'SKU-2'")).isZero();

        flyway("0").migrate();                           // the rollback: the default takes nothing away
        assertThat(stock("SKU-1")).isEqualTo(1000);
    }

    @Test
    void reservedUnitsStayReserved() throws SQLException {
        flyway("0").migrate();
        execute("UPDATE products SET reserved = 30 WHERE sku = 'SKU-9'");   // 30 of its 100 held for orders not paid yet

        flyway("1000").migrate();

        assertThat(stock("SKU-9")).isEqualTo(1000);
        assertThat(query("SELECT reserved FROM products WHERE sku = 'SKU-9'")).isEqualTo(30);
    }

    @Test
    void anImpossibleNumberStopsTheMigration() {
        flyway("0").migrate();
        assertThatThrownBy(() -> flyway("20000000").migrate())
                .hasStackTraceContaining("LAB_STOCK must be 0 to 10000000");
        assertThatThrownBy(() -> flyway("-1").migrate())
                .hasStackTraceContaining("LAB_STOCK must be 0 to 10000000");
        assertThatThrownBy(() -> flyway("lots").migrate())   // not a number at all
                .hasStackTraceContaining("lots");
    }

    // ── helpers ──────────────────────────────────────────────────────────────────────────────────────────────────

    /** Flyway as inventory-service configures it, with the setting that spring.flyway.placeholders passes on. */
    private static Flyway flyway(String labStock) {
        return Flyway.configure()
                .dataSource(postgres.getJdbcUrl(), postgres.getUsername(), postgres.getPassword())
                .locations("classpath:db/migration")
                .placeholders(Map.of("lab-stock", labStock))
                .cleanDisabled(false)   // clean() wipes the schema: allowed in this throwaway container only
                .load();
    }

    private static long stock(String sku) throws SQLException {
        return query("SELECT stock FROM products WHERE sku = '" + sku + "'");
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

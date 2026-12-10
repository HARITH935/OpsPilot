package com.opspilot.inventory.repository;

import com.opspilot.inventory.TestcontainersConfiguration;
import com.opspilot.inventory.model.Product;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.data.jpa.test.autoconfigure.DataJpaTest;
import org.springframework.context.annotation.Import;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * The other half of LabStockMigrationTest: that Spring really hands LAB_STOCK to Flyway (spring.flyway.placeholders in
 * application.yml). Started the way a pod of the chaos cluster starts; Flyway runs before the test, against a real Postgres.
 */
@DataJpaTest(properties = "LAB_STOCK=777")   // the chaos cluster sets more (values-chaos.yaml); any number proves the path
@Import(TestcontainersConfiguration.class)
class LabStockSettingTest {

    @Autowired
    private ProductRepository productRepository;

    @Test
    void theEnvVarReachesTheMigration() {
        assertThat(productRepository.findById("SKU-9")).map(Product::getStock).contains(777);
        assertThat(productRepository.findById("SKU-10")).map(Product::getStock).contains(3);
    }
}

package com.opspilot.inventory;

import com.opspilot.web.WebConfiguration;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.boot.context.properties.ConfigurationPropertiesScan;
import org.springframework.context.annotation.Import;

// Turns on auto-configuration and component scanning for com.opspilot.inventory and its sub-packages
@SpringBootApplication
@ConfigurationPropertiesScan   // also finds @ConfigurationProperties records (ProductCacheProperties) and binds them
@Import(WebConfiguration.class)   // from common-web. Here, not in a class of its own: so @WebMvcTest has it too
public class InventoryServiceApplication {

    public static void main(String[] args) {
        SpringApplication.run(InventoryServiceApplication.class, args);
    }
}

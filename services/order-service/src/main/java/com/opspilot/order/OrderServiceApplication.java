package com.opspilot.order;

import com.opspilot.web.WebConfiguration;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.boot.context.properties.ConfigurationPropertiesScan;
import org.springframework.context.annotation.Import;

// Turns on auto-configuration and component scanning for com.opspilot.order and its sub-packages
@SpringBootApplication
@ConfigurationPropertiesScan   // also finds @ConfigurationProperties records (SagaProperties) and binds them
@Import(WebConfiguration.class)   // from common-web. Here, not in a class of its own: so @WebMvcTest has it too
public class OrderServiceApplication {

    public static void main(String[] args) {
        SpringApplication.run(OrderServiceApplication.class, args);
    }
}

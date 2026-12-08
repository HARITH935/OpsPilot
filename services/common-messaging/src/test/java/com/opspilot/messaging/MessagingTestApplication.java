package com.opspilot.messaging;

import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import org.springframework.boot.SpringBootConfiguration;
import org.springframework.boot.autoconfigure.EnableAutoConfiguration;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Import;

// The smallest Spring Boot app that uses this library, for its tests (@SpringBootTest finds it by package).
// No @EnableScheduling on purpose: the tests call the publisher themselves, so nothing runs in the background.
@SpringBootConfiguration
@EnableAutoConfiguration
@Import({MessagingConfiguration.class, TestListener.class})
class MessagingTestApplication {

    // A real service gets its MeterRegistry from Actuator; this library has no Actuator, so an in-memory one
    @Bean
    MeterRegistry meterRegistry() {
        return new SimpleMeterRegistry();
    }
}

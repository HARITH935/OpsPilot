package com.opspilot.inventory.config;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;

import java.time.Duration;

import static org.assertj.core.api.Assertions.assertThat;

// Starts a tiny Spring context holding only these settings, to check what happens with good and bad values
class ChaosPropertiesTest {

    private final ApplicationContextRunner contextRunner = new ApplicationContextRunner()
            .withUserConfiguration(EnableProperties.class);

    @ParameterizedTest
    @CsvSource({"0ms, 0", "500ms, 500", "10s, 10000"})
    void validDelaysAreBound(String delay, long millis) {
        contextRunner.withPropertyValues("chaos.consumer-delay=" + delay)
                .run(context -> assertThat(context.getBean(ChaosProperties.class).consumerDelay())
                        .isEqualTo(Duration.ofMillis(millis)));
    }

    @Test
    void theLeakyCacheIsOffUnlessSwitchedOn() {
        contextRunner.withPropertyValues("chaos.consumer-delay=0ms")
                .run(context -> assertThat(context.getBean(ChaosProperties.class).leakyCache()).isFalse());
        contextRunner.withPropertyValues("chaos.consumer-delay=0ms", "chaos.leaky-cache=true")
                .run(context -> assertThat(context.getBean(ChaosProperties.class).leakyCache()).isTrue());
    }

    @ParameterizedTest
    @ValueSource(strings = {"-1ms", "11s", "slow"})   // negative, longer than Kafka allows, not a time
    void invalidDelaysStopTheStartup(String delay) {
        contextRunner.withPropertyValues("chaos.consumer-delay=" + delay)
                .run(context -> {
                    assertThat(context).hasFailed();
                    assertThat(context.getStartupFailure()).hasStackTraceContaining("chaos");
                });
    }

    @Test
    void withoutAValueTheStartupStops() {   // application.yml always gives one: ${CHAOS_CONSUMER_DELAY_MS:0}ms
        contextRunner.run(context -> assertThat(context).hasFailed());
    }

    @EnableConfigurationProperties(ChaosProperties.class)
    static class EnableProperties {
    }
}

package com.opspilot.order.config;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;

import static org.assertj.core.api.Assertions.assertThat;

// Starts a tiny Spring context holding only these settings, to check what happens with good and bad values
class ChaosPropertiesTest {

    private final ApplicationContextRunner contextRunner = new ApplicationContextRunner()
            .withUserConfiguration(EnableProperties.class);

    @Test
    void offWhenNotSet() {
        contextRunner.run(context -> {
            ChaosProperties chaos = context.getBean(ChaosProperties.class);
            assertThat(chaos.orderErrorRate()).isZero();
            assertThat(chaos.missingIndex()).isFalse();
        });
    }

    @Test
    void theMissingIndexFlagIsBound() {
        contextRunner.withPropertyValues("chaos.missing-index=true")
                .run(context -> assertThat(context.getBean(ChaosProperties.class).missingIndex()).isTrue());
    }

    @Test
    void aMissingIndexFlagThatIsNotYesOrNoStopsTheStartup() {
        contextRunner.withPropertyValues("chaos.missing-index=maybe")
                .run(context -> assertThat(context).hasFailed());
    }

    @Test
    void aValidRateIsBound() {
        contextRunner.withPropertyValues("chaos.order-error-rate=0.3")
                .run(context -> assertThat(context.getBean(ChaosProperties.class).orderErrorRate()).isEqualTo(0.3));
    }

    @ParameterizedTest
    @ValueSource(strings = {"1.5", "-0.1", "lots"})   // more than all, less than none, not a number
    void anInvalidRateStopsTheStartup(String rate) {
        contextRunner.withPropertyValues("chaos.order-error-rate=" + rate)
                .run(context -> {
                    assertThat(context).hasFailed();   // the service refuses to start
                    assertThat(context.getStartupFailure()).hasStackTraceContaining("chaos");
                });
    }

    @EnableConfigurationProperties(ChaosProperties.class)
    static class EnableProperties {
    }
}

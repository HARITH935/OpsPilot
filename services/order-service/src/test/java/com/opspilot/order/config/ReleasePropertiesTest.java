package com.opspilot.order.config;

import org.junit.jupiter.api.Test;
import org.springframework.boot.autoconfigure.AutoConfigurations;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;
import org.springframework.boot.validation.autoconfigure.ValidationAutoConfiguration;
import org.springframework.context.annotation.Configuration;

import static org.assertj.core.api.Assertions.assertThat;

// RELEASE and FAULT_FAIL_RATE are checked when the service starts: a typing mistake stops it
class ReleasePropertiesTest {

    private final ApplicationContextRunner service = new ApplicationContextRunner()
            .withConfiguration(AutoConfigurations.of(ValidationAutoConfiguration.class))
            .withUserConfiguration(Settings.class);

    @Test
    void knowsTheGoodAndTheBadRelease() {
        service.withPropertyValues("release.name=v1", "release.fail-rate=0.3")
                .run(started -> assertThat(started.getBean(ReleaseProperties.class).bad()).isFalse());
        service.withPropertyValues("release.name=v2-bad", "release.fail-rate=0.3")
                .run(started -> assertThat(started.getBean(ReleaseProperties.class).bad()).isTrue());
    }

    @Test
    void refusesAnUnknownReleaseAndAnImpossibleRate() {
        service.withPropertyValues("release.name=v2", "release.fail-rate=0.3").run(started -> assertThat(started)
                .hasFailed().getFailure().rootCause().hasMessageContaining("must be v1 or v2-bad"));
        service.withPropertyValues("release.name=v2-bad", "release.fail-rate=30").run(started -> assertThat(started)
                .hasFailed().getFailure().rootCause().hasMessageContaining("must be less than or equal to 1.0"));
    }

    @Configuration
    @EnableConfigurationProperties(ReleaseProperties.class)
    static class Settings {
    }
}

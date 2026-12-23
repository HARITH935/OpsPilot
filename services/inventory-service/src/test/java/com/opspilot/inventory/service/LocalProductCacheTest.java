package com.opspilot.inventory.service;

import com.opspilot.inventory.dto.ProductResponse;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.json.JsonMapper;

import java.math.BigDecimal;
import java.time.Clock;

import static org.assertj.core.api.Assertions.assertThat;

// Off, as everywhere but in the chaos lab
class LocalProductCacheTest {

    private static final JsonMapper JSON = JsonMapper.builder().build();
    private static final ProductResponse KEYBOARD =
            new ProductResponse("SKU-1", "Mechanical Keyboard", new BigDecimal("89.99"), 500, 0, 500);

    @Test
    void offItStoresNothing() {
        LocalProductCache cache = new LocalProductCache(false, JSON, Clock.systemUTC());

        cache.put(KEYBOARD);

        assertThat(cache.get("SKU-1")).isEmpty();
        assertThat(cache.size()).isZero();
    }
}

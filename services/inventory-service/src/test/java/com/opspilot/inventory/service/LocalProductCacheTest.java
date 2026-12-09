package com.opspilot.inventory.service;

import com.opspilot.inventory.dto.ProductResponse;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.json.JsonMapper;

import java.math.BigDecimal;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;

import static org.assertj.core.api.Assertions.assertThat;

// The chaos flag CHAOS_LEAKY_CACHE (scenario C02). These tests pin down the two bugs on purpose: whoever fixes the
// leak (Phase 10's code-fix PR) changes them to say what a correct cache does instead.
class LocalProductCacheTest {

    private static final JsonMapper JSON = JsonMapper.builder().build();
    private static final ProductResponse KEYBOARD =
            new ProductResponse("SKU-1", "Mechanical Keyboard", new BigDecimal("89.99"), 500, 0, 500);

    /** A clock that moves 1 ms forward every time it is read, like real requests a moment apart. */
    private static Clock ticking() {
        return new Clock() {
            private Instant now = Instant.parse("2026-12-09T10:00:00Z");

            @Override
            public synchronized Instant instant() {
                now = now.plus(Duration.ofMillis(1));
                return now;
            }

            @Override
            public ZoneOffset getZone() {
                return ZoneOffset.UTC;
            }

            @Override
            public Clock withZone(java.time.ZoneId zone) {
                return this;
            }
        };
    }

    @Test
    void offItStoresNothing() {
        LocalProductCache cache = new LocalProductCache(false, JSON, ticking());

        cache.put(KEYBOARD);

        assertThat(cache.get("SKU-1")).isEmpty();
        assertThat(cache.size()).isZero();
    }

    @Test
    void bug1EveryKeyHoldsTheTimeSoNoReadEverHitsAndNothingIsRemoved() {
        LocalProductCache cache = new LocalProductCache(true, JSON, ticking());

        for (int i = 0; i < 100; i++) {
            cache.put(KEYBOARD);
            assertThat(cache.get("SKU-1")).isEmpty();   // just stored, yet a miss: the key holds the time
        }

        assertThat(cache.size()).isEqualTo(100);        // one product, 100 entries, none ever removed
    }

    @Test
    void withTheClockStoppedTheSameKeyIsFound() {   // proof that the time in the key is what breaks it
        LocalProductCache cache =
                new LocalProductCache(true, JSON, Clock.fixed(Instant.parse("2026-12-09T10:00:00Z"), ZoneOffset.UTC));

        cache.put(KEYBOARD);

        assertThat(cache.get("SKU-1")).contains(KEYBOARD);
    }

    @Test
    void bug2EachEntryKeepsAWhole128KbBuffer() {
        LocalProductCache cache = new LocalProductCache(true, JSON, ticking());

        for (int i = 0; i < 100; i++) {
            cache.put(KEYBOARD);
        }

        // ~150 bytes of JSON per product, but 100 × 128 KB = 12.5 MB kept
        assertThat(cache.retainedBytes()).isEqualTo(100L * LocalProductCache.RENDER_BUFFER_BYTES);
    }
}

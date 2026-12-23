package com.opspilot.inventory.service;

import com.opspilot.inventory.dto.ProductResponse;
import com.opspilot.inventory.repository.ProductRepository;
import org.junit.jupiter.api.Test;
import org.springframework.transaction.support.TransactionOperations;
import tools.jackson.databind.json.JsonMapper;

import java.math.BigDecimal;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.Optional;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * Scenario C02's fault, kept broken on purpose (chaos flag CHAOS_LEAKY_CACHE, ADR 0018): LocalProductCache leaks memory.
 * Bug 1: the key holds the time of the request, so no read ever finds an entry and none is ever removed.
 * Bug 2: each entry keeps a whole 128 KB buffer, though a product's JSON is about 150 bytes.
 * Together about 128 KB more heap for every GET /api/products/{sku}: at the chaos runs' load roughly 45 MB in 3 minutes,
 * against a heap of at most 320 MB. The right fix: a bounded cache keyed by the SKU only.
 *
 * A *FaultTest says "the fault is still there", so a correct fix breaks it. That is why these classes are the one kind
 * of test a fix's sandbox leaves out and the agent isn't shown (ADR 0033 addendum 3). Normal builds run them. A real
 * fix's pull request must delete this class.
 */
class LeakyCacheFaultTest {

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
    void withTheLeakyCacheOnEveryReadStillWorksButLeavesAnEntryBehind() {
        ProductRepository productRepository = mock(ProductRepository.class);
        ProductCache productCache = mock(ProductCache.class);
        LocalProductCache leaky = new LocalProductCache(true, JSON, Clock.systemUTC());
        ProductService service =
                new ProductService(productRepository, TransactionOperations.withoutTransaction(), productCache, leaky);
        when(productCache.get("SKU-1")).thenReturn(Optional.of(KEYBOARD));

        for (int i = 0; i < 3; i++) {
            assertThat(service.getProduct("SKU-1")).isEqualTo(KEYBOARD);   // customers see nothing wrong
        }

        verify(productCache, times(3)).get("SKU-1");   // the "faster" cache never answered: Redis was asked each time
        assertThat(leaky.size()).isEqualTo(3);         // ...and each read left 128 KB behind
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

package com.opspilot.inventory.service;

import com.opspilot.inventory.config.ChaosProperties;
import com.opspilot.inventory.dto.ProductResponse;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Component;
import tools.jackson.databind.json.JsonMapper;

import java.time.Clock;
import java.time.Instant;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Chaos flag CHAOS_LEAKY_CACHE (scenario C02, ADR 0018): an in-memory copy of each product in front of Redis, meant to
 * save the network hop, that LEAKS MEMORY. The bugs are real and deliberate: scenario C02 needs a genuine memory leak
 * in our code for the anomaly detector to notice and for Phase 10 to fix with a code PR (restart = relief for a while,
 * the fix = a bounded cache keyed by sku only). With the flag off (the default) this class stores nothing.
 *
 * <ul>
 *   <li>Bug 1: the key holds the time of the request, so every key is new: no read ever finds an entry, and no entry
 *       is ever removed (no size limit, no expiry).</li>
 *   <li>Bug 2: each entry keeps a whole render buffer, sized for the largest answer (128 KB), though a product's JSON
 *       is about 150 bytes.</li>
 * </ul>
 * Together: about 128 KB more heap for every GET /api/products/{sku}. At the chaos runs' load (~2 product views per
 * second) that is roughly 45 MB in 3 minutes, against a heap of at most 320 MB (half of the pod's 640 Mi).
 */
@Component
public class LocalProductCache {

    private static final Logger log = LoggerFactory.getLogger(LocalProductCache.class);

    static final int RENDER_BUFFER_BYTES = 128 * 1024;   // "room for the largest answer"

    // BUG 1 (C02): requestedAt makes every key unique
    record Key(String sku, Instant requestedAt) { }

    // BUG 2 (C02): the whole buffer is kept, not just the `length` bytes in use
    record Entry(ProductResponse product, byte[] rendered, int length) { }

    private final boolean enabled;
    private final JsonMapper json;
    private final Clock clock;
    private final Map<Key, Entry> entries = new ConcurrentHashMap<>();

    @Autowired   // the constructor Spring uses (the other one is for tests, with a clock they control)
    public LocalProductCache(ChaosProperties chaos, JsonMapper json) {
        this(chaos.leakyCache(), json, Clock.systemUTC());
    }

    LocalProductCache(boolean enabled, JsonMapper json, Clock clock) {
        this.enabled = enabled;
        this.json = json;
        this.clock = clock;
        if (enabled) {
            log.warn("CHAOS: the local product cache is on and leaks memory with every product read (CHAOS_LEAKY_CACHE)");
        }
    }

    Optional<ProductResponse> get(String sku) {
        if (!enabled) {
            return Optional.empty();
        }
        return Optional.ofNullable(entries.get(new Key(sku, clock.instant()))).map(Entry::product);
    }

    void put(ProductResponse product) {
        if (!enabled) {
            return;
        }
        byte[] rendered = json.writeValueAsBytes(product);
        byte[] buffer = new byte[Math.max(RENDER_BUFFER_BYTES, rendered.length)];
        System.arraycopy(rendered, 0, buffer, 0, rendered.length);
        entries.put(new Key(product.sku(), clock.instant()), new Entry(product, buffer, rendered.length));
    }

    /** How many entries it holds, and the bytes their buffers keep (for the tests). */
    int size() {
        return entries.size();
    }

    long retainedBytes() {
        return entries.values().stream().mapToLong(entry -> entry.rendered().length).sum();
    }
}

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
 * An in-memory copy of each product in front of Redis, meant to save the network hop. Off by default, and then it
 * stores nothing (chaos.leaky-cache, ADR 0018).
 */
@Component
public class LocalProductCache {

    private static final Logger log = LoggerFactory.getLogger(LocalProductCache.class);

    static final int RENDER_BUFFER_BYTES = 128 * 1024;   // "room for the largest answer"

    record Key(String sku, Instant requestedAt) { }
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
            log.warn("CHAOS: the local product cache is on (CHAOS_LEAKY_CACHE)");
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

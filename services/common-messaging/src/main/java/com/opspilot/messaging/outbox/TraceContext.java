package com.opspilot.messaging.outbox;

import io.opentelemetry.api.trace.Span;
import io.opentelemetry.api.trace.SpanContext;
import io.opentelemetry.api.trace.propagation.W3CTraceContextPropagator;
import io.opentelemetry.context.Context;
import io.opentelemetry.context.Scope;
import io.opentelemetry.context.propagation.TextMapGetter;
import io.opentelemetry.context.propagation.TextMapSetter;

import java.util.HashMap;
import java.util.Map;

/**
 * Carries a trace across the outbox (step 6.3). The OpenTelemetry Java agent keeps the trace of the request or Kafka
 * message being handled as OpenTelemetry's "current context", and passes it on in every outgoing HTTP call and Kafka
 * message. The outbox breaks that chain: OutboxWriter only saves the event; OutboxPublisher sends it later, on its own
 * thread, where the original trace is no longer current. So the writer saves the current trace as a W3C traceparent,
 * the same text that travels in HTTP and Kafka headers ("00-{trace id}-{span id}-{flags}"), and the publisher makes it
 * current again while it sends. The agent then puts it into the Kafka message, and the next service continues the
 * same trace: one order is one trace, through all four services.
 * <p>
 * Without the agent (unit tests, Docker Compose) the OpenTelemetry API does nothing: there is never a current trace,
 * nothing is saved, and sending works exactly as before.
 */
final class TraceContext {

    private static final String TRACEPARENT = "traceparent";

    // How the propagator writes into and reads from our carrier, a plain map (in HTTP it would be the headers)
    private static final TextMapSetter<Map<String, String>> SETTER = Map::put;
    private static final TextMapGetter<Map<String, String>> GETTER = new TextMapGetter<>() {
        @Override
        public Iterable<String> keys(Map<String, String> carrier) {
            return carrier.keySet();
        }

        @Override
        public String get(Map<String, String> carrier, String key) {
            return carrier == null ? null : carrier.get(key);
        }
    };

    private TraceContext() {
    }

    /** The current trace as a traceparent, or null when there is none. */
    static String currentTraceparent() {
        Map<String, String> carrier = new HashMap<>();
        W3CTraceContextPropagator.getInstance().inject(Context.current(), carrier, SETTER);   // nothing if no trace
        return carrier.get(TRACEPARENT);
    }

    /** The current trace's id (32 hex characters), or null: the envelope's traceId field (Part B §B2.1). */
    static String currentTraceId() {
        SpanContext span = Span.current().getSpanContext();
        return span.isValid() ? span.getTraceId() : null;
    }

    /**
     * Makes the saved trace current until the returned Scope is closed (try-with-resources). Null, or text that is not
     * a valid traceparent, changes nothing: the event is then sent in no particular trace, as before step 6.3.
     */
    static Scope restore(String traceparent) {
        if (traceparent == null) {
            return Scope.noop();
        }
        // Context.root(): the saved trace becomes the only parent, not whatever happens to be current on this thread
        Context saved = W3CTraceContextPropagator.getInstance()
                .extract(Context.root(), Map.of(TRACEPARENT, traceparent), GETTER);
        return saved.makeCurrent();
    }
}

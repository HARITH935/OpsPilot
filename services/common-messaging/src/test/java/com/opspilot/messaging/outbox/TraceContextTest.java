package com.opspilot.messaging.outbox;

import io.opentelemetry.api.trace.Span;
import io.opentelemetry.api.trace.SpanContext;
import io.opentelemetry.api.trace.TraceFlags;
import io.opentelemetry.api.trace.TraceState;
import io.opentelemetry.context.Context;
import io.opentelemetry.context.Scope;
import org.junit.jupiter.api.Test;

import static org.assertj.core.api.Assertions.assertThat;

// Saving and restoring a trace (step 6.3). No agent here: the OpenTelemetry API alone, with a made-up span made current
// by hand, exactly as the agent would for a request.
class TraceContextTest {

    private static final String TRACE_ID = "0af7651916cd43dd8448eb211c80319c";
    private static final String SPAN_ID = "b7ad6b7169203331";
    private static final String TRACEPARENT = "00-" + TRACE_ID + "-" + SPAN_ID + "-01";   // 01 = sampled (recorded)

    @Test
    void withoutATraceThereIsNothingToSave() {
        assertThat(TraceContext.currentTraceparent()).isNull();
        assertThat(TraceContext.currentTraceId()).isNull();
    }

    @Test
    void savesTheCurrentTraceAsATraceparent() {
        SpanContext request = SpanContext.create(TRACE_ID, SPAN_ID, TraceFlags.getSampled(), TraceState.getDefault());
        try (Scope ignored = Context.root().with(Span.wrap(request)).makeCurrent()) {
            assertThat(TraceContext.currentTraceparent()).isEqualTo(TRACEPARENT);
            assertThat(TraceContext.currentTraceId()).isEqualTo(TRACE_ID);
        }
    }

    @Test
    void restoreMakesTheSavedTraceCurrentUntilClosed() {
        try (Scope ignored = TraceContext.restore(TRACEPARENT)) {
            SpanContext current = Span.current().getSpanContext();
            assertThat(current.getTraceId()).isEqualTo(TRACE_ID);
            assertThat(current.getSpanId()).isEqualTo(SPAN_ID);   // the saved span becomes the parent of what follows
            assertThat(current.isRemote()).isTrue();               // it was made elsewhere (in the writer, earlier)
        }
        assertThat(Span.current().getSpanContext().isValid()).isFalse();
    }

    @Test
    void restoringNothingOrGarbageChangesNothing() {
        try (Scope ignored = TraceContext.restore(null)) {
            assertThat(Span.current().getSpanContext().isValid()).isFalse();
        }
        try (Scope ignored = TraceContext.restore("not-a-traceparent")) {
            assertThat(Span.current().getSpanContext().isValid()).isFalse();
        }
    }

    @Test
    void aSavedTraceSurvivesTheRoundTrip() {
        // What the outbox does: save in the writer, restore in the publisher, then save again in the next service
        try (Scope ignored = TraceContext.restore(TRACEPARENT)) {
            assertThat(TraceContext.currentTraceparent()).isEqualTo(TRACEPARENT);
        }
    }
}

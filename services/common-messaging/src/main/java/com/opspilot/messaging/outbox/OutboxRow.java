package com.opspilot.messaging.outbox;

import java.util.UUID;

// One unsent outbox row: the event id, the envelope JSON as stored, and the trace it was written in (W3C traceparent,
// null when there was none; step 6.3)
record OutboxRow(UUID id, String payload, String traceparent) {
}

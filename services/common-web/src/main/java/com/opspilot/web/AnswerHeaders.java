package com.opspilot.web;

/** The two headers on every answer that comes through the API gateway, and what an answer "not right now" says. */
public final class AnswerHeaders {

    // The request's number, a UUID. Only the gateway makes it: it hands it to the service and writes it on the answer
    public static final String REQUEST_ID = "X-Request-Id";

    // Which version answered: order-service's release ("v1", "v2-bad"), "stock-1.0.0" for products
    public static final String SERVICE_VERSION = "X-Service-Version";

    // Retry-After of a 503: in 2 s. Long enough for a restarting service to be back, short enough to wait for
    public static final String TRY_AGAIN_SOON = "2";

    private AnswerHeaders() {
    }
}

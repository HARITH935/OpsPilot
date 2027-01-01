package com.opspilot.order.exception;

/** The bug of the release v2-bad (config.BadRelease): this request fails before anything is read or saved. */
public class BadReleaseException extends RuntimeException {

    private final String release;
    private final String route;

    public BadReleaseException(String release, String method, String pattern, String handler) {
        super(handler + " failed to handle the request");
        this.release = release;
        this.route = method + " " + pattern;
    }

    public String release() {
        return release;
    }

    public String route() {   // "GET /api/orders/{id}"
        return route;
    }
}

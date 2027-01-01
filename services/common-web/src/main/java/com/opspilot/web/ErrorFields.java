package com.opspilot.web;

import org.slf4j.MDC;
import org.springframework.http.HttpStatus;
import org.springframework.http.ProblemDetail;
import org.springframework.web.ErrorResponse;

import java.util.Map;

/**
 * Two more fields in every error body (ProblemDetail, RFC 9457, allows extra ones): {@code code}, a fixed word for
 * programs ("title" and "detail" are sentences for people and may be reworded), and {@code requestId}, the request's
 * number. Spring calls this for every error that is a ProblemDetail, whether our own handler made it or Spring did
 * (bad JSON, unknown address, wrong method).
 */
public class ErrorFields implements ErrorResponse.Interceptor {

    public static final String CODE = "code";
    public static final String REQUEST_ID = "requestId";

    @Override
    public void handleError(ProblemDetail problem, ErrorResponse errorResponse) {
        Map<String, Object> already = problem.getProperties();
        if (already == null || !already.containsKey(CODE)) {   // a handler may have set a more exact one
            problem.setProperty(CODE, codeFor(problem.getStatus()));
        }
        String requestId = MDC.get(RequestInfoFilter.LOG_FIELD);
        if (requestId != null) {
            problem.setProperty(REQUEST_ID, requestId);
        }
    }

    /** The code for a status: its own name, except where the shop's contract has another word for it. */
    public static String codeFor(int status) {
        return switch (status) {
            case 400 -> "VALIDATION_ERROR";
            case 429 -> "RATE_LIMITED";
            case 500 -> "INTERNAL_ERROR";
            default -> {
                HttpStatus named = HttpStatus.resolve(status);   // null: a number without a name
                yield named == null ? "HTTP_" + status : named.name();   // NOT_FOUND, SERVICE_UNAVAILABLE ...
            }
        };
    }
}

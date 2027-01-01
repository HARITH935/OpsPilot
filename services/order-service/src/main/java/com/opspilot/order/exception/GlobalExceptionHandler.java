package com.opspilot.order.exception;

import com.opspilot.web.ErrorFields;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.core.MethodParameter;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.HttpStatusCode;
import org.springframework.http.ProblemDetail;
import org.springframework.http.ResponseEntity;
import org.springframework.validation.method.ParameterErrors;
import org.springframework.validation.method.ParameterValidationResult;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.context.request.WebRequest;
import org.springframework.web.method.annotation.HandlerMethodValidationException;
import org.springframework.web.servlet.mvc.method.annotation.ResponseEntityExceptionHandler;

import java.util.Map;
import java.util.Objects;
import java.util.TreeMap;

/**
 * Turns every error into an RFC 9457 ProblemDetail (application/problem+json).
 * The parent class already handles Spring's own errors: bad JSON, wrong types, unknown URLs, wrong content type.
 * common-web adds "code" and "requestId" to each; a handler sets "code" itself where the status alone says too little.
 */
@RestControllerAdvice
public class GlobalExceptionHandler extends ResponseEntityExceptionHandler {

    private static final Logger log = LoggerFactory.getLogger(GlobalExceptionHandler.class);
    private static final String ORDER_SERVICE_ERROR = "ORDER_SERVICE_ERROR";

    @ExceptionHandler(OrderNotFoundException.class)
    ProblemDetail handleOrderNotFound(OrderNotFoundException ex) {
        ProblemDetail problem = ProblemDetail.forStatusAndDetail(HttpStatus.NOT_FOUND, ex.getMessage());
        problem.setTitle("Order not found");
        return problem;
    }

    @ExceptionHandler(IdempotencyKeyReusedException.class)
    ProblemDetail handleIdempotencyKeyReused(IdempotencyKeyReusedException ex) {
        ProblemDetail problem = ProblemDetail.forStatusAndDetail(HttpStatus.UNPROCESSABLE_CONTENT, ex.getMessage());
        problem.setTitle("Idempotency-Key reused");
        problem.setProperty(ErrorFields.CODE, "IDEMPOTENCY_KEY_REUSED");
        return problem;
    }

    // The release v2-bad. One line and no stack trace: it would only show where the failure is made. The values are in
    // the text and, in JSON logs, also fields of their own, so a search for error_code finds these lines and no others
    @ExceptionHandler(BadReleaseException.class)
    ProblemDetail handleBadRelease(BadReleaseException ex) {
        log.atError()
                .addKeyValue("release", ex.release())
                .addKeyValue("error_code", ORDER_SERVICE_ERROR)
                .addKeyValue("route", ex.route())
                .log("{} ({}): release={} error_code={}", ex.getMessage(), ex.route(), ex.release(), ORDER_SERVICE_ERROR);
        ProblemDetail problem = ProblemDetail.forStatusAndDetail(
                HttpStatus.INTERNAL_SERVER_ERROR, "Order service failed to handle the request");
        problem.setProperty(ErrorFields.CODE, ORDER_SERVICE_ERROR);
        return problem;
    }

    // Invalid @Valid @RequestBody on a method WITHOUT other constraints: add "errors": {field → message}
    @Override
    protected ResponseEntity<Object> handleMethodArgumentNotValid(
            MethodArgumentNotValidException ex, HttpHeaders headers, HttpStatusCode status, WebRequest request) {
        Map<String, String> errors = new TreeMap<>();   // sorted by name: stable, readable output
        ex.getBindingResult().getFieldErrors().forEach(e -> addError(errors, e.getField(), e.getDefaultMessage()));

        ProblemDetail problem = ex.getBody();
        problem.setProperty("errors", errors);
        return handleExceptionInternal(ex, problem, headers, status, request);
    }

    // Raised instead of the one above when the method also has constraints on headers / query params (e.g. @Max on size).
    // Produces the same "errors" shape, so clients see one format.
    @Override
    protected ResponseEntity<Object> handleHandlerMethodValidationException(
            HandlerMethodValidationException ex, HttpHeaders headers, HttpStatusCode status, WebRequest request) {
        Map<String, String> errors = new TreeMap<>();
        for (ParameterValidationResult result : ex.getParameterValidationResults()) {
            if (result instanceof ParameterErrors bodyErrors) {   // a @Valid @RequestBody: one entry per invalid field
                bodyErrors.getFieldErrors().forEach(e -> addError(errors, e.getField(), e.getDefaultMessage()));
            } else {                                               // a header or query parameter
                String name = requestName(result.getMethodParameter());
                result.getResolvableErrors().forEach(e -> addError(errors, name, e.getDefaultMessage()));
            }
        }

        ProblemDetail problem = ex.getBody();
        problem.setProperty("errors", errors);
        return handleExceptionInternal(ex, problem, headers, status, request);
    }

    // Last resort: never leak stack traces or internals to clients, but log everything for us
    @ExceptionHandler(Exception.class)
    ProblemDetail handleUnexpected(Exception ex) {
        log.error("Unhandled exception", ex);
        return ProblemDetail.forStatusAndDetail(HttpStatus.INTERNAL_SERVER_ERROR, "Unexpected error");
    }

    private static void addError(Map<String, String> errors, String name, String message) {
        errors.merge(name, Objects.requireNonNullElse(message, "is invalid"), (first, second) -> first + "; " + second);
    }

    // The name the client actually sent: "Idempotency-Key" for the header, "size" for ?size=
    private static String requestName(MethodParameter parameter) {
        RequestHeader header = parameter.getParameterAnnotation(RequestHeader.class);
        return header != null && !header.name().isEmpty() ? header.name() : parameter.getParameterName();
    }
}

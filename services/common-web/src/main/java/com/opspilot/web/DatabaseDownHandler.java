package com.opspilot.web;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.dao.DataAccessResourceFailureException;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.ProblemDetail;
import org.springframework.http.ResponseEntity;
import org.springframework.transaction.CannotCreateTransactionException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

/**
 * No database connection: 503 "not right now" with a waiting time, instead of 500 "we made a mistake". Nothing was
 * done, so asking again is safe.
 *
 * <p>How long a request waits for a connection first is Hikari's connection-timeout (30 s unless set). The gateway
 * gives up after 2 s, so a customer sees this answer only where that time is shorter (deploy/docker).
 */
@RestControllerAdvice
@Order(Ordered.HIGHEST_PRECEDENCE)   // before the service's own handler, whose last resort would answer 500
public class DatabaseDownHandler {

    private static final Logger log = LoggerFactory.getLogger(DatabaseDownHandler.class);

    // The first: no connection to start a transaction with (database gone, or every connection in use).
    // The second: no connection for a single query, or it broke during the query.
    @ExceptionHandler({CannotCreateTransactionException.class, DataAccessResourceFailureException.class})
    ResponseEntity<ProblemDetail> handleNoDatabase(Exception ex) {
        log.error("No database connection", ex);   // with its cause: only the log says which database and why
        ProblemDetail problem = ProblemDetail.forStatusAndDetail(HttpStatus.SERVICE_UNAVAILABLE,
                "This can't be answered right now. Nothing was changed, so it is safe to try again.");
        problem.setTitle("Service unavailable");
        return ResponseEntity.status(HttpStatus.SERVICE_UNAVAILABLE)
                .header(HttpHeaders.RETRY_AFTER, AnswerHeaders.TRY_AGAIN_SOON)
                .body(problem);
    }
}

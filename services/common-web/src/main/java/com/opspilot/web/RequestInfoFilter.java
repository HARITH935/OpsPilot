package com.opspilot.web;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.slf4j.MDC;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.web.filter.OncePerRequestFilter;

import java.io.IOException;
import java.util.regex.Pattern;

/**
 * Around every request of a service: the answer says which version made it (X-Service-Version), and every log line
 * written meanwhile carries the request's number. So the number on a customer's error leads to its lines in the log.
 *
 * <p>The number comes from the API gateway (X-Request-Id). A request sent to the service directly has none.
 */
@Order(Ordered.HIGHEST_PRECEDENCE)   // the outermost filter: whoever answers, the header is already there
public class RequestInfoFilter extends OncePerRequestFilter {

    // MDC = "mapped diagnostic context": values the logger keeps per thread and adds to each line as a field
    public static final String LOG_FIELD = "request_id";

    // Only what the gateway makes, a UUID: nobody writes a text of their own into our log by calling a service directly
    private static final Pattern UUID_TEXT = Pattern.compile("[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}");

    private final String version;

    public RequestInfoFilter(@Value("${spring.application.version}") String version) {   // application.yml
        this.version = version;
    }

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        response.setHeader(AnswerHeaders.SERVICE_VERSION, version);
        String requestId = request.getHeader(AnswerHeaders.REQUEST_ID);
        if (requestId == null || !UUID_TEXT.matcher(requestId).matches()) {
            chain.doFilter(request, response);
            return;
        }
        MDC.put(LOG_FIELD, requestId);
        try {
            chain.doFilter(request, response);
        } finally {
            MDC.remove(LOG_FIELD);   // the thread goes on to another request
        }
    }
}

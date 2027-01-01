package com.opspilot.gateway.filter;

import com.opspilot.web.AnswerHeaders;
import com.opspilot.web.RequestInfoFilter;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletRequestWrapper;
import jakarta.servlet.http.HttpServletResponse;
import jakarta.servlet.http.HttpServletResponseWrapper;
import org.slf4j.MDC;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

import java.io.IOException;
import java.util.Collections;
import java.util.Enumeration;
import java.util.List;
import java.util.UUID;

/**
 * Gives every request a number of its own, a UUID. It goes to the service with the request, into the log lines of the
 * gateway and the service, and back with the answer (X-Request-Id; an error also has it in its body). So the number a
 * customer sees on an error leads to what happened. It is the first filter, before Spring Security: a request that is
 * refused (401, 429) has one too.
 *
 * <p>A number the client sends along is replaced: two requests could carry the same one, or any text for our logs.
 *
 * <p>X-Service-Version says who made the answer. It starts as the gateway's own version, for the answers the gateway
 * gives itself; a service's version takes its place.
 */
@Component
@Order(Ordered.HIGHEST_PRECEDENCE)
public class RequestNumberFilter extends OncePerRequestFilter {

    private final String version;

    public RequestNumberFilter(@Value("${spring.application.version}") String version) {   // application.yml
        this.version = version;
    }

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        String number = UUID.randomUUID().toString();
        response.setHeader(AnswerHeaders.REQUEST_ID, number);
        response.setHeader(AnswerHeaders.SERVICE_VERSION, version);
        MDC.put(RequestInfoFilter.LOG_FIELD, number);   // on every log line of this thread until it is removed
        try {
            chain.doFilter(new NumberedRequest(request, number), new OneVersionResponse(response));
        } finally {
            MDC.remove(RequestInfoFilter.LOG_FIELD);
        }
    }

    // The request as the client sent it, but with our number: the gateway copies these headers to the service
    private static final class NumberedRequest extends HttpServletRequestWrapper {

        private final String number;

        NumberedRequest(HttpServletRequest request, String number) {
            super(request);
            this.number = number;
        }

        @Override
        public String getHeader(String name) {
            return AnswerHeaders.REQUEST_ID.equalsIgnoreCase(name) ? number : super.getHeader(name);
        }

        @Override
        public Enumeration<String> getHeaders(String name) {
            return AnswerHeaders.REQUEST_ID.equalsIgnoreCase(name)
                    ? Collections.enumeration(List.of(number)) : super.getHeaders(name);
        }

        @Override
        public Enumeration<String> getHeaderNames() {
            List<String> names = Collections.list(super.getHeaderNames());
            names.removeIf(AnswerHeaders.REQUEST_ID::equalsIgnoreCase);   // the client's own, in whatever spelling
            names.add(AnswerHeaders.REQUEST_ID);
            return Collections.enumeration(names);
        }
    }

    // Spring Cloud Gateway copies a service's headers with addHeader, which would leave two versions on the answer
    private static final class OneVersionResponse extends HttpServletResponseWrapper {

        OneVersionResponse(HttpServletResponse response) {
            super(response);
        }

        @Override
        public void addHeader(String name, String value) {
            if (AnswerHeaders.SERVICE_VERSION.equalsIgnoreCase(name)) {
                setHeader(name, value);   // replaces the gateway's
            } else {
                super.addHeader(name, value);
            }
        }
    }
}

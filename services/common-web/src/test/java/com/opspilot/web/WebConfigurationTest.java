package com.opspilot.web;

import jakarta.servlet.http.HttpServletRequest;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.autoconfigure.EnableAutoConfiguration;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.system.CapturedOutput;
import org.springframework.boot.test.system.OutputCaptureExtension;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.Import;
import org.springframework.dao.DataAccessResourceFailureException;
import org.springframework.http.HttpStatus;
import org.springframework.http.ProblemDetail;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.transaction.CannotCreateTransactionException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.servlet.mvc.method.annotation.ResponseEntityExceptionHandler;

import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

// The module inside a tiny service of its own, with the same kind of error handler the real ones have
@SpringBootTest(properties = {"spring.application.version=v1", "logging.pattern.correlation=[%X{request_id:-}] "})
@AutoConfigureMockMvc
@ExtendWith(OutputCaptureExtension.class)
class WebConfigurationTest {

    private static final String REQUEST_ID = "3f6c2a3e-6e1e-4c0a-9d3b-0a7d2f6b9c11";

    @Autowired
    private MockMvc mockMvc;

    @Test
    void everyAnswerSaysWhichVersionMadeIt() throws Exception {
        mockMvc.perform(get("/things/fine")).andExpect(status().isOk())
                .andExpect(header().string("X-Service-Version", "v1"));
        mockMvc.perform(get("/things/broken")).andExpect(status().isInternalServerError())
                .andExpect(header().string("X-Service-Version", "v1"));
        mockMvc.perform(get("/nowhere")).andExpect(status().isNotFound())
                .andExpect(header().string("X-Service-Version", "v1"));
    }

    @Test
    void everyErrorHasACodeAndTheRequestsNumber() throws Exception {
        mockMvc.perform(get("/things/broken").header("X-Request-Id", REQUEST_ID))
                .andExpect(status().isInternalServerError())
                .andExpect(jsonPath("$.detail").value("Unexpected error"))   // what was there before stays
                .andExpect(jsonPath("$.instance").value("/things/broken"))
                .andExpect(jsonPath("$.code").value("INTERNAL_ERROR"))
                .andExpect(jsonPath("$.requestId").value(REQUEST_ID));
        // Errors Spring itself makes get them too
        mockMvc.perform(get("/nowhere").header("X-Request-Id", REQUEST_ID)).andExpect(status().isNotFound())
                .andExpect(jsonPath("$.code").value("NOT_FOUND")).andExpect(jsonPath("$.requestId").value(REQUEST_ID));
        mockMvc.perform(post("/things/fine").header("X-Request-Id", REQUEST_ID)).andExpect(status().isMethodNotAllowed())
                .andExpect(jsonPath("$.code").value("METHOD_NOT_ALLOWED")).andExpect(jsonPath("$.requestId").value(REQUEST_ID));
    }

    @Test
    void aMoreExactCodeStays() throws Exception {
        mockMvc.perform(get("/things/reused")).andExpect(status().isUnprocessableContent())
                .andExpect(jsonPath("$.code").value("IDEMPOTENCY_KEY_REUSED"));
    }

    @Test
    void theRequestsNumberIsInTheLogAndGoneAfterwards(CapturedOutput log) throws Exception {
        mockMvc.perform(get("/things/fine").header("X-Request-Id", REQUEST_ID)).andExpect(status().isOk());
        assertThat(log).containsPattern("\\[" + REQUEST_ID + "] .*looking at fine");
        assertThat(MDC.get("request_id")).isNull();   // MockMvc runs on this very thread: nothing is left behind
    }

    @Test
    void aTextThatIsNoUuidIsNobodysNumber(CapturedOutput log) throws Exception {
        for (String text : new String[]{"fake\nERROR all is lost", "1", REQUEST_ID + "0", REQUEST_ID.toUpperCase()}) {
            mockMvc.perform(get("/things/broken").header("X-Request-Id", text))
                    .andExpect(jsonPath("$.requestId").doesNotExist());
        }
        assertThat(log).doesNotContain("all is lost");
    }

    @Test
    void withoutADatabaseConnectionTheAnswerIs503WithAWaitingTime(CapturedOutput log) throws Exception {
        for (String how : new String[]{"no-transaction", "no-connection"}) {
            mockMvc.perform(get("/things/" + how))
                    .andExpect(status().isServiceUnavailable())
                    .andExpect(header().string("Retry-After", "2"))
                    .andExpect(header().string("X-Service-Version", "v1"))
                    .andExpect(jsonPath("$.code").value("SERVICE_UNAVAILABLE"))
                    .andExpect(content().string(org.hamcrest.Matchers.not(org.hamcrest.Matchers.containsString("secret-host"))));
        }
        assertThat(log).contains("No database connection").contains("secret-host");   // the reason: in our log only
    }

    @Test
    void theCodeIsTheStatusNameExceptWhereTheContractHasAnotherWord() {
        assertThat(ErrorFields.codeFor(400)).isEqualTo("VALIDATION_ERROR");
        assertThat(ErrorFields.codeFor(404)).isEqualTo("NOT_FOUND");
        assertThat(ErrorFields.codeFor(405)).isEqualTo("METHOD_NOT_ALLOWED");
        assertThat(ErrorFields.codeFor(429)).isEqualTo("RATE_LIMITED");
        assertThat(ErrorFields.codeFor(500)).isEqualTo("INTERNAL_ERROR");
        assertThat(ErrorFields.codeFor(503)).isEqualTo("SERVICE_UNAVAILABLE");
        assertThat(ErrorFields.codeFor(599)).isEqualTo("HTTP_599");
    }

    @Configuration(proxyBeanMethods = false)
    @EnableAutoConfiguration
    @Import({WebConfiguration.class, Things.class, LastResort.class})
    static class TinyService {
    }

    @RestController
    static class Things {

        @GetMapping("/things/{how}")
        String thing(@PathVariable String how, HttpServletRequest request) {
            LoggerFactory.getLogger(Things.class).info("looking at {}", how);
            switch (how) {
                case "broken" -> throw new IllegalStateException("a bug");
                case "reused" -> throw new UnsupportedOperationException("the same key again");
                case "no-transaction" -> throw new CannotCreateTransactionException("no connection to secret-host");
                case "no-connection" -> throw new DataAccessResourceFailureException("lost secret-host");
                default -> {
                    return UUID.randomUUID().toString();
                }
            }
        }
    }

    // Like the services' GlobalExceptionHandler: Spring's own errors, one of ours, and "anything else is a 500"
    @RestControllerAdvice
    static class LastResort extends ResponseEntityExceptionHandler {

        @ExceptionHandler(UnsupportedOperationException.class)
        ProblemDetail handleReused() {
            ProblemDetail problem = ProblemDetail.forStatusAndDetail(HttpStatus.UNPROCESSABLE_CONTENT, "used before");
            problem.setProperty(ErrorFields.CODE, "IDEMPOTENCY_KEY_REUSED");
            return problem;
        }

        @ExceptionHandler(Exception.class)
        ProblemDetail handleUnexpected() {
            return ProblemDetail.forStatusAndDetail(HttpStatus.INTERNAL_SERVER_ERROR, "Unexpected error");
        }
    }
}

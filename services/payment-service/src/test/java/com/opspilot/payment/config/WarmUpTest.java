package com.opspilot.payment.config;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;

import static org.assertj.core.api.Assertions.assertThat;

// WarmUp's request loop against a fake payment-service (the JDK's built-in HTTP server): no Spring, no Docker
class WarmUpTest {

    private static final String ID_1 = "11111111-1111-1111-1111-111111111111";
    private static final String ID_2 = "22222222-2222-2222-2222-222222222222";
    private static final String PAGE_WITH_PAYMENTS = """
            {"content":[
              {"id":"%s","orderId":"%s","amount":89.99,"status":"COMPLETED","failureReason":null,
               "createdAt":"2026-12-08T10:00:00Z","refundedAt":null},
              {"id":"%s","orderId":"%s","amount":29.99,"status":"FAILED","failureReason":"DECLINED",
               "createdAt":"2026-12-08T10:00:01Z","refundedAt":null}],
             "page":0,"size":20,"totalElements":2,"totalPages":1}""".formatted(ID_1, ID_2, ID_2, ID_1);
    private static final String EMPTY_PAGE = """
            {"content":[],"page":0,"size":20,"totalElements":0,"totalPages":0}""";

    private final List<String> paths = new CopyOnWriteArrayList<>();   // what the fake server was asked for
    private HttpServer server;

    @AfterEach
    void stopServer() {
        if (server != null) {
            server.stop(0);
        }
    }

    @Test
    void readsTheListAndEachPayment() throws IOException {
        String baseUrl = fakePayments(PAGE_WITH_PAYMENTS, 0, false);

        WarmUp.Result result = WarmUp.warmUp(baseUrl, 10, Duration.ofSeconds(10));

        assertThat(result.answered()).isEqualTo(10);
        assertThat(result.failed()).isZero();
        assertThat(paths).hasSize(10).contains("/api/payments", "/api/payments/" + ID_1, "/api/payments/" + ID_2);
    }

    @Test
    void withoutPaymentsAskForARandomIdAndTakeThe404() throws IOException {
        String baseUrl = fakePayments(EMPTY_PAGE, 0, false);

        WarmUp.Result result = WarmUp.warmUp(baseUrl, 6, Duration.ofSeconds(10));

        assertThat(result.answered()).isEqualTo(6);
        assertThat(result.failed()).isZero();
        assertThat(paths).filteredOn(p -> p.startsWith("/api/payments/")).hasSize(3);
    }

    @Test
    void serverErrorsAreCountedNotThrown() throws IOException {
        String baseUrl = fakePayments(PAGE_WITH_PAYMENTS, 0, true);

        WarmUp.Result result = WarmUp.warmUp(baseUrl, 6, Duration.ofSeconds(10));

        assertThat(result.answered()).isZero();
        assertThat(result.failed()).isEqualTo(6);
    }

    @Test
    void nothingListeningIsCountedNotThrown() throws IOException {
        int closedPort;
        try (ServerSocket socket = new ServerSocket(0)) {   // a port that was free a moment ago: nobody listens now
            closedPort = socket.getLocalPort();
        }

        WarmUp.Result result = WarmUp.warmUp("http://localhost:" + closedPort, 5, Duration.ofSeconds(10));

        assertThat(result.answered()).isZero();
        assertThat(result.failed()).isEqualTo(5);
        assertThat(result.took()).isLessThan(Duration.ofSeconds(5));   // refused at once, no waiting
    }

    @Test
    void stopsAtMaxDurationWhenTheServiceIsSlow() throws IOException {
        String baseUrl = fakePayments(PAGE_WITH_PAYMENTS, 300, false);   // every answer takes 300 ms

        WarmUp.Result result = WarmUp.warmUp(baseUrl, 100, Duration.ofSeconds(1));

        assertThat(result.answered()).isBetween(1, 5);   // ~1 s / 300 ms, far from 100
        assertThat(result.took()).isLessThan(Duration.ofSeconds(3));
    }

    /** The list answers listPage; a known id 200, an unknown one 404. serverError: everything answers 500. */
    private String fakePayments(String listPage, long delayMs, boolean serverError) throws IOException {
        server = HttpServer.create(new InetSocketAddress("localhost", 0), 0);
        server.createContext("/api/payments", exchange -> {
            String path = exchange.getRequestURI().getPath();
            paths.add(path);
            pause(delayMs);
            if (serverError) {
                answer(exchange, 500, "{}");
            } else if (path.equals("/api/payments")) {
                answer(exchange, 200, listPage);
            } else if (path.endsWith(ID_1) || path.endsWith(ID_2)) {
                answer(exchange, 200, "{}");
            } else {
                answer(exchange, 404, "{\"title\":\"Not Found\"}");
            }
        });
        server.start();
        return "http://localhost:" + server.getAddress().getPort();
    }

    private static void pause(long ms) {
        try {
            Thread.sleep(ms);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    private static void answer(HttpExchange exchange, int status, String json) throws IOException {
        byte[] body = json.getBytes(StandardCharsets.UTF_8);
        exchange.getResponseHeaders().add("Content-Type", "application/json");
        exchange.sendResponseHeaders(status, body.length);
        exchange.getResponseBody().write(body);
        exchange.close();
    }
}

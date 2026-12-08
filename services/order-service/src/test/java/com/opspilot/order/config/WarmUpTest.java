package com.opspilot.order.config;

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

// WarmUp's request loop against a fake order-service (the JDK's built-in HTTP server): no Spring, no Docker
class WarmUpTest {

    private static final String ID_1 = "11111111-1111-1111-1111-111111111111";
    private static final String ID_2 = "22222222-2222-2222-2222-222222222222";
    private static final String PAGE_WITH_ORDERS = """
            {"content":[
              {"id":"%s","customerId":"c1","status":"CONFIRMED","totalAmount":89.99,"createdAt":"2026-12-08T10:00:00Z"},
              {"id":"%s","customerId":"c2","status":"PENDING","totalAmount":null,"createdAt":"2026-12-08T10:00:01Z"}],
             "page":0,"size":20,"totalElements":2,"totalPages":1}""".formatted(ID_1, ID_2);
    private static final String EMPTY_PAGE = """
            {"content":[],"page":0,"size":20,"totalElements":0,"totalPages":0}""";

    private final List<String> requests = new CopyOnWriteArrayList<>();   // "METHOD path" as the fake server saw them
    private final List<String> postBodies = new CopyOnWriteArrayList<>();
    private HttpServer server;

    @AfterEach
    void stopServer() {
        if (server != null) {
            server.stop(0);
        }
    }

    @Test
    void readsTheListEachOrderAndPostsAnInvalidOrder() throws IOException {
        String baseUrl = fakeOrders(PAGE_WITH_ORDERS, 0, false);

        WarmUp.Result result = WarmUp.warmUp(baseUrl, 9, Duration.ofSeconds(10));

        assertThat(result.answered()).isEqualTo(9);   // the 400s of the POSTs count as answered: expected
        assertThat(result.failed()).isZero();
        assertThat(requests).hasSize(9).contains("GET /api/orders", "GET /api/orders/" + ID_1,
                "GET /api/orders/" + ID_2, "POST /api/orders");
        // Never a real order: every POST is the one without items, which validation rejects
        assertThat(postBodies).hasSize(3).containsOnly(WarmUp.ORDER_WITHOUT_ITEMS);
    }

    @Test
    void withoutOrdersAskForARandomIdAndTakeThe404() throws IOException {
        String baseUrl = fakeOrders(EMPTY_PAGE, 0, false);

        WarmUp.Result result = WarmUp.warmUp(baseUrl, 6, Duration.ofSeconds(10));

        assertThat(result.answered()).isEqualTo(6);
        assertThat(result.failed()).isZero();
        assertThat(requests).filteredOn(r -> r.startsWith("GET /api/orders/")).hasSize(2);
    }

    @Test
    void serverErrorsAreCountedNotThrown() throws IOException {
        String baseUrl = fakeOrders(PAGE_WITH_ORDERS, 0, true);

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
        String baseUrl = fakeOrders(PAGE_WITH_ORDERS, 300, false);   // every answer takes 300 ms

        WarmUp.Result result = WarmUp.warmUp(baseUrl, 100, Duration.ofSeconds(1));

        assertThat(result.answered()).isBetween(1, 5);   // ~1 s / 300 ms, far from 100
        assertThat(result.took()).isLessThan(Duration.ofSeconds(3));
    }

    /**
     * The list answers listPage; a known id 200, an unknown one 404; a POST 400 (as validation would).
     * serverError: everything answers 500 instead.
     */
    private String fakeOrders(String listPage, long delayMs, boolean serverError) throws IOException {
        server = HttpServer.create(new InetSocketAddress("localhost", 0), 0);
        server.createContext("/api/orders", exchange -> {
            String method = exchange.getRequestMethod();
            String path = exchange.getRequestURI().getPath();
            requests.add(method + " " + path);
            if (method.equals("POST")) {
                postBodies.add(new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8));
            }
            pause(delayMs);
            if (serverError) {
                answer(exchange, 500, "{}");
            } else if (method.equals("POST")) {
                answer(exchange, 400, "{\"title\":\"Bad Request\"}");
            } else if (path.equals("/api/orders")) {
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

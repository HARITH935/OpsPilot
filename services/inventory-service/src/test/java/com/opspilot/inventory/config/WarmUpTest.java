package com.opspilot.inventory.config;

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

// WarmUp's request loop against a fake inventory (the JDK's built-in HTTP server): no Spring, no Docker
class WarmUpTest {

    private static final String PAGE = """
            {"content":[
              {"sku":"SKU-1","name":"Keyboard","price":89.99,"stock":500,"reserved":0,"available":500},
              {"sku":"SKU-2","name":"Mouse","price":29.99,"stock":800,"reserved":0,"available":800}],
             "page":0,"size":20,"totalElements":2,"totalPages":1}""";
    private static final String PRODUCT =
            """
            {"sku":"SKU-1","name":"Keyboard","price":89.99,"stock":500,"reserved":0,"available":500}""";

    private final List<String> paths = new CopyOnWriteArrayList<>();   // what the fake server was asked for
    private HttpServer server;

    @AfterEach
    void stopServer() {
        if (server != null) {
            server.stop(0);
        }
    }

    @Test
    void callsTheListAndEachProductUntilItHasSentAllRequests() throws IOException {
        String baseUrl = fakeInventory(0, 200);

        WarmUp.Result result = WarmUp.warmUp(baseUrl, 10, Duration.ofSeconds(10));

        assertThat(result.answered()).isEqualTo(10);
        assertThat(result.failed()).isZero();
        assertThat(paths).hasSize(10)
                .contains("/api/products", "/api/products/SKU-1", "/api/products/SKU-2");   // both SKUs from the list
    }

    @Test
    void errorAnswersAreCountedNotThrown() throws IOException {
        String baseUrl = fakeInventory(0, 500);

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
        String baseUrl = fakeInventory(300, 200);   // every answer takes 300 ms

        WarmUp.Result result = WarmUp.warmUp(baseUrl, 100, Duration.ofSeconds(1));

        assertThat(result.answered()).isBetween(1, 5);   // ~1 s / 300 ms, far from 100
        assertThat(result.took()).isLessThan(Duration.ofSeconds(3));
    }

    /** Answers the list with PAGE and any single product with PRODUCT, after delayMs, with the given status. */
    private String fakeInventory(long delayMs, int status) throws IOException {
        server = HttpServer.create(new InetSocketAddress("localhost", 0), 0);
        server.createContext("/api/products", exchange -> answer(exchange, delayMs, status));
        server.start();
        return "http://localhost:" + server.getAddress().getPort();
    }

    private void answer(HttpExchange exchange, long delayMs, int status) throws IOException {
        String path = exchange.getRequestURI().getPath();
        paths.add(path);
        try {
            Thread.sleep(delayMs);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
        byte[] body = (path.equals("/api/products") ? PAGE : PRODUCT).getBytes(StandardCharsets.UTF_8);
        exchange.getResponseHeaders().add("Content-Type", "application/json");
        exchange.sendResponseHeaders(status, body.length);
        exchange.getResponseBody().write(body);
        exchange.close();
    }
}

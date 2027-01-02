package com.opspilot.gateway;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpRequest.BodyPublishers;
import java.net.http.HttpResponse;
import java.net.http.HttpResponse.BodyHandlers;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Map;

import static org.assertj.core.api.Assertions.assertThat;

// The shop's website at the gateway's own address (WebsiteConfig). On a real port: MockMvc doesn't follow the way from
// "/shop/" to its index.html, and only a real server shows what it makes of an address like "/../outside.txt".
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = "gateway.rate-limit.enabled=false")
class WebsiteTest {

    @TempDir
    static Path parent;

    private static final FakeService products = FakeService.start();
    private static final HttpClient browser = HttpClient.newHttpClient();   // doesn't follow redirects by itself

    @LocalServerPort
    private int port;

    @DynamicPropertySource
    static void website(DynamicPropertyRegistry registry) throws IOException {
        write("site/index.html", "the first page");
        write("site/shop/index.html", "the shop");
        write("site/opspilot/index.html", "OpsPilot");
        write("site/assets/shop-1a2b3c.js", "let cart = []");
        write("outside.txt", "nobody's business");
        registry.add("gateway.website.folder", () -> parent.resolve("site").toString());
        registry.add("INVENTORY_SERVICE_URL", products::url);
    }

    private static void write(String name, String text) throws IOException {
        Path file = parent.resolve(name);
        Files.createDirectories(file.getParent());
        Files.writeString(file, text);
    }

    @AfterAll
    static void stop() {
        products.close();
    }

    @ParameterizedTest
    @CsvSource({"/, the first page", "/shop/, the shop", "/opspilot/, OpsPilot"})
    void aFolderIsItsPage(String path, String text) throws Exception {
        HttpResponse<String> page = get(path);

        assertThat(page.statusCode()).isEqualTo(200);
        assertThat(page.body()).isEqualTo(text);
        assertThat(page.headers().firstValue("Content-Type")).hasValueSatisfying(type -> assertThat(type).startsWith("text/html"));
    }

    @ParameterizedTest
    @ValueSource(strings = {"/shop", "/opspilot"})
    void withoutTheSlashTheBrowserIsSentThere(String path) throws Exception {
        HttpResponse<String> answer = get(path);

        assertThat(answer.statusCode()).isEqualTo(302);
        assertThat(answer.headers().firstValue("Location")).hasValueSatisfying(to -> assertThat(to).endsWith(path + "/"));
    }

    @Test
    void aFileIsAskedForAgainButSentOnlyWhenItHasChanged() throws Exception {
        HttpResponse<String> script = get("/assets/shop-1a2b3c.js");
        assertThat(script.body()).isEqualTo("let cart = []");
        assertThat(script.headers().firstValue("Content-Type")).hasValue("text/javascript");
        assertThat(script.headers().firstValue("Cache-Control")).hasValue("no-cache");

        String changed = script.headers().firstValue("Last-Modified").orElseThrow();
        HttpResponse<String> again = send(request("/assets/shop-1a2b3c.js").header("If-Modified-Since", changed));
        assertThat(again.statusCode()).isEqualTo(304);
        assertThat(again.body()).isEmpty();
    }

    @Test
    void theApiIsAtTheSameAddress() throws Exception {
        products.answer(200, "{\"content\":[]}", Map.of());

        HttpResponse<String> answer = get("/api/products");

        assertThat(answer.statusCode()).isEqualTo(200);
        assertThat(answer.body()).isEqualTo("{\"content\":[]}");
    }

    @ParameterizedTest
    @ValueSource(strings = {"/internal/reserve", "/shop/nothing.js", "/assets/", "/outside.txt"})
    void anyOtherAddressIsNotFound(String path) throws Exception {
        HttpResponse<String> answer = get(path);

        assertThat(answer.statusCode()).isEqualTo(404);
        assertThat(answer.body()).contains("\"code\":\"NOT_FOUND\"");
    }

    @ParameterizedTest
    @ValueSource(strings = {"/../outside.txt", "/%2e%2e/outside.txt", "/shop/..%2f..%2foutside.txt", "/shop/..%5c..%5coutside.txt",
            "/shop/%252e%252e/%252e%252e/outside.txt", "//outside.txt", "/..;/outside.txt"})
    void nothingOutsideTheFolderIsHandedOut(String path) throws Exception {
        HttpResponse<String> answer = get(path);

        assertThat(answer.statusCode()).isBetween(400, 499);
        assertThat(answer.body()).doesNotContain("nobody's business");
    }

    @ParameterizedTest
    @ValueSource(strings = {"POST", "PUT", "DELETE"})
    void nobodyCanChangeAFile(String method) throws Exception {
        HttpResponse<String> answer = send(request("/index.html").method(method, BodyPublishers.ofString("mine")));

        assertThat(answer.statusCode()).isEqualTo(405);
        assertThat(get("/").body()).isEqualTo("the first page");
    }

    private HttpResponse<String> get(String path) throws Exception {
        return send(request(path));
    }

    private HttpRequest.Builder request(String path) {
        return HttpRequest.newBuilder(URI.create("http://localhost:" + port + path));
    }

    private static HttpResponse<String> send(HttpRequest.Builder request) throws Exception {
        return browser.send(request.build(), BodyHandlers.ofString());
    }
}

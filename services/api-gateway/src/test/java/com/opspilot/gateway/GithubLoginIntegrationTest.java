package com.opspilot.gateway;

import com.opspilot.gateway.service.LoginStateCookie;
import com.opspilot.gateway.service.TokenCookie;
import com.opspilot.gateway.service.TokenService;
import jakarta.servlet.http.Cookie;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.mock.web.MockHttpServletResponse;
import org.springframework.security.config.oauth2.client.CommonOAuth2Provider;
import org.springframework.security.oauth2.client.registration.ClientRegistration;
import org.springframework.security.oauth2.client.registration.ClientRegistrationRepository;
import org.springframework.security.oauth2.client.registration.InMemoryClientRegistrationRepository;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.context.bean.override.convention.TestBean;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.request.MockHttpServletRequestBuilder;
import org.springframework.web.util.UriComponentsBuilder;

import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Map;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * "Log in with GitHub", the whole way through the real gateway: the redirect to GitHub, GitHub sending the browser back
 * with a code, the gateway swapping it (two fake GitHub servers stand in for github.com and api.github.com), the
 * token cookie, then using it: who am I, the CSRF lock on writes, the roles, logout.
 *
 * <p>Rate limiting is off here, so this test needs no Redis and no Docker: it is about logging in, not about
 * counting requests (RateLimitIntegrationTest does that).
 */
@SpringBootTest(properties = {"gateway.rate-limit.enabled=false",
        "gateway.github-login.enabled=true", "gateway.github-login.client-id=test-client-id",
        "gateway.github-login.client-secret=test-client-secret",   // a test value, not a secret
        "gateway.github-login.admin-logins=the-admin", "gateway.github-login.success-url=http://localhost:5173/"})
@AutoConfigureMockMvc
class GithubLoginIntegrationTest {

    private static final String NEW_PRODUCT = "{\"sku\":\"SKU-T1\",\"name\":\"Test\",\"price\":9.99,\"stock\":5}";

    private static final FakeService githubLogin = FakeService.start();   // github.com/login/oauth/access_token
    private static final FakeService githubApi = FakeService.start();     // api.github.com/user
    private static final FakeService products = FakeService.start();
    private static final FakeService orders = FakeService.start();
    private static final FakeService agent = FakeService.start();        // the incident history (12.2)

    // GitHub's registration as the gateway builds it (GithubLoginConfig), but with the fakes' addresses
    @TestBean
    private ClientRegistrationRepository githubClientRegistrations;

    static ClientRegistrationRepository githubClientRegistrations() {
        ClientRegistration github = CommonOAuth2Provider.GITHUB.getBuilder("github")
                .clientId("test-client-id").clientSecret("test-client-secret")
                .redirectUri("{baseUrl}/login/oauth2/code/{registrationId}")
                .authorizationUri("https://github.example/login/oauth/authorize")   // only the browser goes there
                .tokenUri(githubLogin.url() + "/login/oauth/access_token")
                .userInfoUri(githubApi.url() + "/user")
                .clientSettings(ClientRegistration.ClientSettings.builder().requireProofKey(true).build())
                .build();
        return new InMemoryClientRegistrationRepository(github);
    }

    @DynamicPropertySource
    static void serviceUrls(DynamicPropertyRegistry registry) {
        registry.add("INVENTORY_SERVICE_URL", products::url);
        registry.add("ORDER_SERVICE_URL", orders::url);
        registry.add("AGENT_SERVICE_URL", agent::url);
    }

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private TokenService tokens;

    @BeforeEach
    void reset() {
        githubLogin.reset();
        githubApi.reset();
        products.reset();
        orders.reset();
        githubLogin.answer(200, "{\"access_token\":\"gho_test\",\"token_type\":\"bearer\",\"scope\":\"read:user\"}",
                Map.of());
    }

    @AfterAll
    static void stop() {
        githubLogin.close();
        githubApi.close();
        products.close();
        orders.close();
    }

    @Test
    void theLoginStartsAtGithubWithStateAndPkce() throws Exception {
        MockHttpServletResponse start = mockMvc.perform(get("/oauth2/authorization/github"))
                .andExpect(status().isFound()).andReturn().getResponse();

        Map<String, String> query = UriComponentsBuilder.fromUriString(start.getRedirectedUrl()).build()
                .getQueryParams().toSingleValueMap();
        assertThat(start.getRedirectedUrl()).startsWith("https://github.example/login/oauth/authorize?");
        assertThat(query).containsEntry("client_id", "test-client-id")
                .containsEntry("redirect_uri", "http://localhost/login/oauth2/code/github")
                .containsEntry("code_challenge_method", "S256")
                .containsKeys("state", "code_challenge");
        assertThat(start.getCookie(LoginStateCookie.NAME)).isNotNull();   // what it needs to check the return
        assertThat(start.getCookie("JSESSIONID")).isNull();               // and no session on the gateway
    }

    @Test
    void anAllowListedUserComesBackAsAdminWithTheTokenInACookie() throws Exception {
        MockHttpServletResponse back = logIn("The-Admin");   // GitHub logins ignore case

        assertThat(back.getRedirectedUrl()).isEqualTo("http://localhost:5173/");
        Cookie token = back.getCookie(TokenCookie.NAME);
        assertThat(token.isHttpOnly()).isTrue();
        assertThat(token.getSecure()).isTrue();
        assertThat(token.getAttribute("SameSite")).isEqualTo("Lax");
        assertThat(token.getMaxAge()).isEqualTo(1800);
        assertThat(back.getCookie(LoginStateCookie.NAME).getMaxAge()).isZero();   // used once, deleted

        // How the gateway swapped the code: with our secret (HTTP Basic) and the PKCE secret of this login
        FakeService.Received swap = githubLogin.lastReceived();
        assertThat(swap.method()).isEqualTo("POST");
        assertThat(swap.header("Authorization")).startsWith("Basic ");
        assertThat(swap.body()).contains("grant_type=authorization_code", "code=one-time-code", "code_verifier=");
        assertThat(githubApi.lastReceived().header("Authorization")).isEqualTo("Bearer gho_test");

        mockMvc.perform(get("/auth/me").cookie(token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.subject").value("github:The-Admin"))
                .andExpect(jsonPath("$.roles[0]").value("ADMIN"));
    }

    @Test
    void aWriteWithTheCookieNeedsTheCsrfToken() throws Exception {
        Cookie token = logIn("the-admin").getCookie(TokenCookie.NAME);
        products.answer(201, NEW_PRODUCT, Map.of());

        mockMvc.perform(newProduct().cookie(token))
                .andExpect(status().isForbidden())
                .andExpect(jsonPath("$.title").value("CSRF token missing"));
        assertThat(products.received()).isEmpty();

        // The page's way: every answer carries the XSRF-TOKEN cookie, the page copies it into the header
        Cookie csrf = mockMvc.perform(get("/auth/me").cookie(token)).andReturn().getResponse().getCookie("XSRF-TOKEN");
        assertThat(csrf.isHttpOnly()).isFalse();   // our own page must be able to read this one
        mockMvc.perform(newProduct().cookie(token, csrf).header("X-XSRF-TOKEN", csrf.getValue()))
                .andExpect(status().isCreated());
        assertThat(products.received()).hasSize(1);
    }

    @Test
    void aQueryWithTheCookieNeedsNoCsrfTokenButAnOrderStillDoes() throws Exception {
        // /graphql only reads (the agent's schema has no mutation): a logged-in page sends its query as it is
        Cookie token = logIn("someone-else").getCookie(TokenCookie.NAME);
        agent.answer(200, "{\"data\":{\"incidents\":{\"edges\":[]}}}", Map.of());

        mockMvc.perform(post("/graphql").cookie(token).contentType(MediaType.APPLICATION_JSON)
                        .content("{\"query\":\"{ incidents { edges { cursor } } }\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.incidents.edges").isEmpty());
        assertThat(agent.lastReceived().pathAndQuery()).isEqualTo("/graphql");

        // any other write with that cookie keeps its lock
        mockMvc.perform(post("/api/orders").cookie(token).contentType(MediaType.APPLICATION_JSON).content("{}"))
                .andExpect(status().isForbidden());
        assertThat(orders.received()).isEmpty();
    }

    @Test
    void anyoneElseIsAViewerAndMayNotChangeTheCatalogue() throws Exception {
        // Phase 12's acceptance: a GitHub user who isn't on the list gets VIEWER and a 403 on an admin action
        Cookie token = logIn("someone-else").getCookie(TokenCookie.NAME);
        Cookie csrf = mockMvc.perform(get("/auth/me").cookie(token))
                .andExpect(jsonPath("$.roles[0]").value("VIEWER"))
                .andReturn().getResponse().getCookie("XSRF-TOKEN");

        mockMvc.perform(newProduct().cookie(token, csrf).header("X-XSRF-TOKEN", csrf.getValue()))
                .andExpect(status().isForbidden())
                .andExpect(jsonPath("$.title").value("Not allowed"));
        assertThat(products.received()).isEmpty();
    }

    @Test
    void aReturnWithAnotherStateIsRefusedBeforeAskingGithub() throws Exception {
        Cookie loginState = start().getCookie(LoginStateCookie.NAME);

        MockHttpServletResponse back = mockMvc.perform(get("/login/oauth2/code/github")
                        .param("code", "one-time-code").param("state", "someone-elses-state").cookie(loginState))
                .andExpect(status().isFound()).andReturn().getResponse();

        assertThat(back.getRedirectedUrl()).isEqualTo("http://localhost:5173/?login=failed");
        assertThat(back.getCookie(TokenCookie.NAME)).isNull();
        assertThat(githubLogin.received()).isEmpty();   // the code was never sent to GitHub
    }

    @Test
    void aReturnWithoutTheLoginCookieIsRefused() throws Exception {
        String state = stateOf(start());

        MockHttpServletResponse back = mockMvc.perform(get("/login/oauth2/code/github")
                        .param("code", "one-time-code").param("state", state))   // another browser: no cookie
                .andExpect(status().isFound()).andReturn().getResponse();

        assertThat(back.getRedirectedUrl()).isEqualTo("http://localhost:5173/?login=failed");
        assertThat(back.getCookie(TokenCookie.NAME)).isNull();
    }

    @Test
    void theLoginCookieIsNotAnAccessToken() throws Exception {
        // Same signing key as the access tokens, but another issuer: the gateway refuses it as a token
        String loginState = start().getCookie(LoginStateCookie.NAME).getValue();
        mockMvc.perform(get("/auth/me").header(HttpHeaders.AUTHORIZATION, "Bearer " + loginState))
                .andExpect(status().isUnauthorized());
    }

    @Test
    void aDeadTokenCookieIsDeletedSoReadingTheShopWorksAgain() throws Exception {
        MockHttpServletResponse refused = mockMvc.perform(get("/api/products/SKU-1")
                        .cookie(new Cookie(TokenCookie.NAME, "not-a-jwt")))
                .andExpect(status().isUnauthorized()).andReturn().getResponse();

        assertThat(refused.getCookie(TokenCookie.NAME).getMaxAge()).isZero();
        mockMvc.perform(get("/api/products/SKU-1")).andExpect(status().isOk());   // the next try, without it
    }

    @Test
    void logoutDeletesTheCookie() throws Exception {
        Cookie token = logIn("someone-else").getCookie(TokenCookie.NAME);
        Cookie csrf = mockMvc.perform(get("/auth/me").cookie(token)).andReturn().getResponse().getCookie("XSRF-TOKEN");

        MockHttpServletResponse out = mockMvc.perform(post("/auth/logout").cookie(token, csrf)
                        .header("X-XSRF-TOKEN", csrf.getValue()))
                .andExpect(status().isNoContent()).andReturn().getResponse();

        assertThat(out.getCookie(TokenCookie.NAME).getMaxAge()).isZero();
    }

    @Test
    void aTokenInTheHeaderAndAnAnonymousOrderNeedNoCsrfToken() throws Exception {
        // Locust, the e2e tests, the evals and the agent send their token in the header: no browser, nothing to forge
        products.answer(201, NEW_PRODUCT, Map.of());
        String admin = tokens.issue("demo:admin", List.of("ADMIN")).value();
        mockMvc.perform(newProduct().header(HttpHeaders.AUTHORIZATION, "Bearer " + admin))
                .andExpect(status().isCreated());

        // Ordering without logging in stays open, and without a login cookie there is nothing to protect
        orders.answer(202, "{\"orderId\":\"o-1\"}", Map.of());
        mockMvc.perform(post("/api/orders").contentType(MediaType.APPLICATION_JSON).content("{}"))
                .andExpect(status().isAccepted());
    }

    @Test
    void whoAmIWithoutATokenIs401() throws Exception {
        mockMvc.perform(get("/auth/me")).andExpect(status().isUnauthorized());
    }

    @Test
    void thereIsNoGeneratedLoginPage() throws Exception {
        mockMvc.perform(get("/login")).andExpect(status().isNotFound());
    }

    // The two steps a browser takes, with GitHub answering "this is <login>"
    private MockHttpServletResponse logIn(String login) throws Exception {
        githubApi.answer(200, "{\"id\":583231,\"login\":\"" + login + "\"}", Map.of());
        MockHttpServletResponse start = start();
        return mockMvc.perform(get("/login/oauth2/code/github")
                        .param("code", "one-time-code").param("state", stateOf(start))
                        .cookie(start.getCookie(LoginStateCookie.NAME)))
                .andExpect(status().isFound()).andReturn().getResponse();
    }

    private MockHttpServletResponse start() throws Exception {
        return mockMvc.perform(get("/oauth2/authorization/github")).andReturn().getResponse();
    }

    // As GitHub reads it: the state ends in '=', which travels percent-encoded in the URL
    private static String stateOf(MockHttpServletResponse start) {
        String encoded = UriComponentsBuilder.fromUriString(start.getRedirectedUrl()).build().getQueryParams()
                .getFirst("state");
        return URLDecoder.decode(encoded, StandardCharsets.UTF_8);
    }

    private static MockHttpServletRequestBuilder newProduct() {
        return post("/api/products").contentType(MediaType.APPLICATION_JSON).content(NEW_PRODUCT);
    }
}

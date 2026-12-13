package com.opspilot.gateway.service;

import com.nimbusds.jose.JOSEException;
import com.nimbusds.jose.jwk.JWKSet;
import com.nimbusds.jose.jwk.RSAKey;
import com.nimbusds.jose.jwk.gen.RSAKeyGenerator;
import com.nimbusds.jose.jwk.source.ImmutableJWKSet;
import com.opspilot.gateway.config.JwtProperties;
import jakarta.servlet.http.Cookie;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpHeaders;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;
import org.springframework.security.oauth2.core.endpoint.OAuth2AuthorizationRequest;
import org.springframework.security.oauth2.jwt.NimbusJwtEncoder;

import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Map;
import java.util.Set;

import static org.assertj.core.api.Assertions.assertThat;

// The cookie that remembers a GitHub login between "off to GitHub" and "back from GitHub". Plain unit test with a
// real key: what is saved comes back unchanged, and anything not exactly as saved comes back as nothing.
class LoginStateCookieTest {

    private static final JwtProperties JWT = new JwtProperties("opspilot-gateway", Duration.ofMinutes(30), null, null);

    private final RSAKey key = newKey();
    private final LoginStateCookie loginState = loginStateAt(Clock.systemUTC(), key);

    // What Spring makes for a GitHub login with PKCE: the challenge goes to GitHub, the verifier stays with us
    private final OAuth2AuthorizationRequest started = OAuth2AuthorizationRequest.authorizationCode()
            .authorizationUri("https://github.com/login/oauth/authorize")
            .clientId("Ov23li-client-id")
            .redirectUri("http://localhost/login/oauth2/code/github")
            .scopes(Set.of("read:user"))
            .state("random-state-123")
            .additionalParameters(Map.of("code_challenge", "hash-of-verifier", "code_challenge_method", "S256"))
            .attributes(Map.of("registration_id", "github", "code_verifier", "the-pkce-secret"))
            .build();

    @Test
    void whatWasSavedComesBackWhenGithubReturnsTheSameState() {
        Cookie cookie = save(loginState, started);

        OAuth2AuthorizationRequest back = loginState.loadAuthorizationRequest(callback("random-state-123", cookie));

        assertThat(back).isNotNull();
        assertThat(back.getState()).isEqualTo("random-state-123");
        assertThat(back.getClientId()).isEqualTo("Ov23li-client-id");
        assertThat(back.getRedirectUri()).isEqualTo("http://localhost/login/oauth2/code/github");
        assertThat(back.getAuthorizationUri()).isEqualTo("https://github.com/login/oauth/authorize");
        assertThat(back.getScopes()).containsExactly("read:user");
        assertThat(back.getAdditionalParameters()).containsEntry("code_challenge", "hash-of-verifier");
        assertThat(back.<String>getAttribute("code_verifier")).isEqualTo("the-pkce-secret");   // sent with the code
        assertThat(back.<String>getAttribute("registration_id")).isEqualTo("github");
    }

    @Test
    void theCookieIsHiddenFromScriptsAndOnlySentBackToTheCallbackForFiveMinutes() {
        MockHttpServletResponse response = new MockHttpServletResponse();
        loginState.saveAuthorizationRequest(started, new MockHttpServletRequest(), response);

        assertThat(response.getHeader(HttpHeaders.SET_COOKIE))
                .startsWith(LoginStateCookie.NAME + "=")
                .contains("Path=/login/oauth2/code/", "Max-Age=300", "Secure", "HttpOnly", "SameSite=Lax");
    }

    @Test
    void anotherStateFindsNothing() {
        // Someone slips their own code + state into this browser (login CSRF): the state doesn't match the cookie
        Cookie cookie = save(loginState, started);
        assertThat(loginState.loadAuthorizationRequest(callback("attackers-state", cookie))).isNull();
        assertThat(loginState.loadAuthorizationRequest(callback(null, cookie))).isNull();
    }

    @Test
    void noCookieFindsNothing() {
        assertThat(loginState.loadAuthorizationRequest(callback("random-state-123", null))).isNull();
    }

    @Test
    void aChangedCookieFindsNothing() {
        Cookie cookie = save(loginState, started);
        String[] parts = cookie.getValue().split("\\.");   // header.claims.signature
        String otherClaims = save(loginState, OAuth2AuthorizationRequest.from(started).state("x").build())
                .getValue().split("\\.")[1];
        Cookie changed = new Cookie(LoginStateCookie.NAME, parts[0] + "." + otherClaims + "." + parts[2]);

        assertThat(loginState.loadAuthorizationRequest(callback("x", changed))).isNull();
    }

    @Test
    void aCookieSignedWithAnotherKeyFindsNothing() {
        Cookie forged = save(loginStateAt(Clock.systemUTC(), newKey()), started);
        assertThat(loginState.loadAuthorizationRequest(callback("random-state-123", forged))).isNull();
    }

    @Test
    void anExpiredCookieFindsNothing() {
        // Saved 10 minutes ago: past its 5 minutes, and past the 60 s of clock skew the check allows
        Clock tenMinutesAgo = Clock.fixed(Instant.now().minus(Duration.ofMinutes(10)), ZoneOffset.UTC);
        Cookie old = save(loginStateAt(tenMinutesAgo, key), started);
        assertThat(loginState.loadAuthorizationRequest(callback("random-state-123", old))).isNull();
    }

    @Test
    void anAccessTokenIsNotALoginCookie() {
        // Same key, but issued by the gateway as an access token: another issuer, so it is refused here
        String accessToken = new TokenService(encoder(key), key, JWT, Clock.systemUTC())
                .issue("github:octocat", List.of("ADMIN")).value();
        Cookie cookie = new Cookie(LoginStateCookie.NAME, accessToken);
        assertThat(loginState.loadAuthorizationRequest(callback("random-state-123", cookie))).isNull();
    }

    @Test
    void removingReturnsTheLoginOnceAndDeletesTheCookie() {
        Cookie cookie = save(loginState, started);
        MockHttpServletResponse response = new MockHttpServletResponse();

        assertThat(loginState.removeAuthorizationRequest(callback("random-state-123", cookie), response)).isNotNull();
        assertThat(response.getHeader(HttpHeaders.SET_COOKIE))
                .startsWith(LoginStateCookie.NAME + "=;").contains("Max-Age=0", "Path=/login/oauth2/code/");
    }

    private static Cookie save(LoginStateCookie loginState, OAuth2AuthorizationRequest request) {
        MockHttpServletResponse response = new MockHttpServletResponse();
        loginState.saveAuthorizationRequest(request, new MockHttpServletRequest(), response);
        return response.getCookie(LoginStateCookie.NAME);
    }

    private static MockHttpServletRequest callback(String state, Cookie cookie) {
        MockHttpServletRequest request = new MockHttpServletRequest("GET", "/login/oauth2/code/github");
        request.setParameter("code", "one-time-code");
        if (state != null) {
            request.setParameter("state", state);
        }
        if (cookie != null) {
            request.setCookies(cookie);
        }
        return request;
    }

    private static LoginStateCookie loginStateAt(Clock clock, RSAKey key) {
        try {
            return new LoginStateCookie(encoder(key), key, JWT, clock);
        } catch (JOSEException e) {
            throw new IllegalStateException(e);
        }
    }

    private static NimbusJwtEncoder encoder(RSAKey key) {
        return new NimbusJwtEncoder(new ImmutableJWKSet<>(new JWKSet(key)));
    }

    private static RSAKey newKey() {
        try {
            return new RSAKeyGenerator(2048).keyIDFromThumbprint(true).generate();
        } catch (JOSEException e) {
            throw new IllegalStateException(e);
        }
    }
}

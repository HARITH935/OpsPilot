package com.opspilot.gateway.service;

import com.opspilot.gateway.config.JwtProperties;
import jakarta.servlet.http.Cookie;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpHeaders;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;

import java.time.Duration;

import static org.assertj.core.api.Assertions.assertThat;

// Where the gateway finds a token, and what the cookie looks like. Plain unit test: no Spring, mock requests.
class TokenCookieTest {

    private final TokenCookie tokenCookie =
            new TokenCookie(new JwtProperties("opspilot-gateway", Duration.ofMinutes(30), null, null));

    @Test
    void theHeaderIsReadFirst() {
        MockHttpServletRequest request = new MockHttpServletRequest();
        request.addHeader(HttpHeaders.AUTHORIZATION, "Bearer from-header");
        request.setCookies(new Cookie(TokenCookie.NAME, "from-cookie"));

        assertThat(tokenCookie.resolve(request)).isEqualTo("from-header");
        assertThat(TokenCookie.authenticatesWithCookie(request)).isFalse();   // so no CSRF check either
    }

    @Test
    void withoutAHeaderTheCookieIsUsed() {
        MockHttpServletRequest request = new MockHttpServletRequest();
        request.setCookies(new Cookie("other", "x"), new Cookie(TokenCookie.NAME, "from-cookie"));

        assertThat(tokenCookie.resolve(request)).isEqualTo("from-cookie");
        assertThat(TokenCookie.authenticatesWithCookie(request)).isTrue();
    }

    @Test
    void neitherMeansAnonymous() {
        MockHttpServletRequest request = new MockHttpServletRequest();
        assertThat(tokenCookie.resolve(request)).isNull();

        request.setCookies(new Cookie(TokenCookie.NAME, ""));   // what a deleted cookie can leave behind
        assertThat(tokenCookie.resolve(request)).isNull();
    }

    @Test
    void theCookieIsHiddenFromScriptsHttpsOnlyAndLivesAsLongAsTheToken() {
        MockHttpServletResponse response = new MockHttpServletResponse();
        tokenCookie.write(response, "eyJ.token");

        assertThat(response.getHeader(HttpHeaders.SET_COOKIE))
                .startsWith(TokenCookie.NAME + "=eyJ.token")
                .contains("Path=/", "Max-Age=1800", "Secure", "HttpOnly", "SameSite=Lax");
    }

    @Test
    void clearingDeletesItRightAway() {
        MockHttpServletResponse response = new MockHttpServletResponse();
        tokenCookie.clear(response);

        assertThat(response.getHeader(HttpHeaders.SET_COOKIE)).startsWith(TokenCookie.NAME + "=;").contains("Max-Age=0");
    }
}

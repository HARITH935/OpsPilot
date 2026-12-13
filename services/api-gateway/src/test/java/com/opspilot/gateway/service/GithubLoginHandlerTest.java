package com.opspilot.gateway.service;

import com.nimbusds.jose.JOSEException;
import com.nimbusds.jose.jwk.JWKSet;
import com.nimbusds.jose.jwk.RSAKey;
import com.nimbusds.jose.jwk.gen.RSAKeyGenerator;
import com.nimbusds.jose.jwk.source.ImmutableJWKSet;
import com.opspilot.gateway.config.GithubLoginProperties;
import com.opspilot.gateway.config.JwtProperties;
import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;
import org.springframework.security.authentication.TestingAuthenticationToken;
import org.springframework.security.authentication.BadCredentialsException;
import org.springframework.security.core.authority.AuthorityUtils;
import org.springframework.security.oauth2.core.user.DefaultOAuth2User;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.security.oauth2.jwt.NimbusJwtDecoder;
import org.springframework.security.oauth2.jwt.NimbusJwtEncoder;

import java.time.Clock;
import java.time.Duration;
import java.util.List;
import java.util.Map;

import static org.assertj.core.api.Assertions.assertThat;

// What happens once GitHub has said who the user is. Plain unit test: a real key, a GitHub user made by hand.
class GithubLoginHandlerTest {

    private final RSAKey key = newKey();
    private final JwtProperties jwt = new JwtProperties("opspilot-gateway", Duration.ofMinutes(30), null, null);
    private final GithubLoginHandler handler = new GithubLoginHandler(
            new TokenService(new NimbusJwtEncoder(new ImmutableJWKSet<>(new JWKSet(key))), key, jwt, Clock.systemUTC()),
            new TokenCookie(jwt),
            new GithubLoginProperties(true, "id", "secret", List.of("Octocat", " second-admin "), null,
                    "http://localhost:5173/"));

    @Test
    void anAllowListedUserGetsAdminInTheCookieAndGoesOnToTheCommandCenter() throws Exception {
        MockHttpServletResponse response = loginAs("octocat");   // GitHub logins ignore case: Octocat is listed

        assertThat(response.getRedirectedUrl()).isEqualTo("http://localhost:5173/");
        Jwt token = decode(response.getCookie(TokenCookie.NAME).getValue());
        assertThat(token.getSubject()).isEqualTo("github:octocat");
        assertThat(token.getClaimAsStringList("roles")).containsExactly("ADMIN");
    }

    @Test
    void everyoneElseIsAViewer() throws Exception {
        Jwt token = decode(loginAs("someone-else").getCookie(TokenCookie.NAME).getValue());
        assertThat(token.getClaimAsStringList("roles")).containsExactly("VIEWER");
    }

    @Test
    void spacesInTheListDontMatter() {
        assertThat(handler.rolesFor("second-admin")).containsExactly("ADMIN");   // listed as " second-admin "
    }

    @Test
    void aFailedLoginGivesNoTokenAndSaysSo() throws Exception {
        MockHttpServletResponse response = new MockHttpServletResponse();
        handler.onAuthenticationFailure(new MockHttpServletRequest(), response,
                new BadCredentialsException("authorization_request_not_found"));

        assertThat(response.getRedirectedUrl()).isEqualTo("http://localhost:5173/?login=failed");
        assertThat(response.getCookie(TokenCookie.NAME)).isNull();
    }

    private MockHttpServletResponse loginAs(String login) throws Exception {
        // GitHub's /user answer, the part we use: a numeric id (Spring's name for the user) and the login
        var user = new DefaultOAuth2User(AuthorityUtils.createAuthorityList("OAUTH2_USER"),
                Map.of("id", 583231, "login", login), "id");
        MockHttpServletResponse response = new MockHttpServletResponse();
        handler.onAuthenticationSuccess(new MockHttpServletRequest(), response, new TestingAuthenticationToken(user, null));
        return response;
    }

    private Jwt decode(String token) throws JOSEException {
        return NimbusJwtDecoder.withPublicKey(key.toRSAPublicKey()).build().decode(token);
    }

    private static RSAKey newKey() {
        try {
            return new RSAKeyGenerator(2048).keyIDFromThumbprint(true).generate();
        } catch (JOSEException e) {
            throw new IllegalStateException(e);
        }
    }
}

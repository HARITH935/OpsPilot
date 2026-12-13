package com.opspilot.gateway.service;

import com.nimbusds.jose.JOSEException;
import com.nimbusds.jose.jwk.RSAKey;
import com.opspilot.gateway.config.JwtProperties;
import jakarta.servlet.http.Cookie;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpHeaders;
import org.springframework.http.ResponseCookie;
import org.springframework.security.oauth2.client.web.AuthorizationRequestRepository;
import org.springframework.security.oauth2.core.endpoint.OAuth2AuthorizationRequest;
import org.springframework.security.oauth2.core.endpoint.OAuth2ParameterNames;
import org.springframework.security.oauth2.jose.jws.SignatureAlgorithm;
import org.springframework.security.oauth2.jwt.JwsHeader;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.security.oauth2.jwt.JwtClaimsSet;
import org.springframework.security.oauth2.jwt.JwtDecoder;
import org.springframework.security.oauth2.jwt.JwtEncoder;
import org.springframework.security.oauth2.jwt.JwtEncoderParameters;
import org.springframework.security.oauth2.jwt.JwtException;
import org.springframework.security.oauth2.jwt.JwtValidators;
import org.springframework.security.oauth2.jwt.NimbusJwtDecoder;
import org.springframework.stereotype.Component;
import org.springframework.web.util.WebUtils;

import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Remembers a GitHub login while the user is away at GitHub. The login takes two requests: first the gateway sends the
 * browser to GitHub with a random "state" (and a PKCE secret), then GitHub sends it back with a one-time code and that
 * same state. The gateway must remember what it sent in between, to check the state (so nobody can slip their own
 * code into someone else's browser) and to send the PKCE secret along with the code.
 *
 * <p>Spring keeps this in a server-side session by default. The gateway has no sessions (a second gateway pod
 * wouldn't know the first pod's), so it goes into a cookie instead, signed with the gateway's own key as a small
 * JWT: the browser holds it, but any change breaks the signature. It lives 5 minutes, only for the path GitHub returns
 * to, and is deleted as soon as it is used. Its issuer differs from the access tokens', so neither kind of token is
 * accepted in place of the other (ADR 0022).
 */
@Component
public class LoginStateCookie implements AuthorizationRequestRepository<OAuth2AuthorizationRequest> {

    public static final String NAME = "opspilot_login";
    static final Duration LIFETIME = Duration.ofMinutes(5);   // time to click "Authorize" at GitHub
    static final String CALLBACK_PATH = "/login/oauth2/code/";   // the cookie is sent to this path only

    private static final Logger log = LoggerFactory.getLogger(LoginStateCookie.class);

    private final JwtEncoder encoder;
    private final JwtDecoder decoder;
    private final String keyId;
    private final String issuer;
    private final Clock clock;

    public LoginStateCookie(JwtEncoder encoder, RSAKey signingKey, JwtProperties properties, Clock clock)
            throws JOSEException {
        this.encoder = encoder;
        this.keyId = signingKey.getKeyID();
        this.issuer = properties.issuer() + "/github-login";   // ≠ the access tokens' issuer, on purpose
        this.clock = clock;
        NimbusJwtDecoder decoder = NimbusJwtDecoder.withPublicKey(signingKey.toRSAPublicKey())
                .signatureAlgorithm(SignatureAlgorithm.RS256).build();
        decoder.setJwtValidator(JwtValidators.createDefaultWithIssuer(issuer));   // our signature, not expired, this issuer
        this.decoder = decoder;
    }

    // Step 1, before the browser goes to GitHub
    @Override
    public void saveAuthorizationRequest(OAuth2AuthorizationRequest authorizationRequest, HttpServletRequest request,
                                         HttpServletResponse response) {
        if (authorizationRequest == null) {   // Spring's way of saying "forget it"
            clear(response);
            return;
        }
        Instant now = clock.instant().truncatedTo(ChronoUnit.SECONDS);
        JwtClaimsSet claims = JwtClaimsSet.builder()
                .issuer(issuer)
                .issuedAt(now)
                .expiresAt(now.plus(LIFETIME))
                .claim("authorizationUri", authorizationRequest.getAuthorizationUri())
                .claim("clientId", authorizationRequest.getClientId())
                .claim("redirectUri", authorizationRequest.getRedirectUri())
                .claim("scopes", List.copyOf(authorizationRequest.getScopes()))
                .claim("state", authorizationRequest.getState())
                // code_challenge (sent to GitHub) and registration_id + code_verifier (kept for step 2): all text
                .claim("parameters", strings(authorizationRequest.getAdditionalParameters()))
                .claim("attributes", strings(authorizationRequest.getAttributes()))
                .build();
        JwsHeader header = JwsHeader.with(SignatureAlgorithm.RS256).keyId(keyId).build();
        String value = encoder.encode(JwtEncoderParameters.from(header, claims)).getTokenValue();
        response.addHeader(HttpHeaders.SET_COOKIE, cookie(value, LIFETIME).toString());
    }

    // Step 2, when GitHub sends the browser back: what step 1 saved, if it is genuine and its state matches
    @Override
    public OAuth2AuthorizationRequest loadAuthorizationRequest(HttpServletRequest request) {
        Cookie cookie = WebUtils.getCookie(request, NAME);
        String state = request.getParameter(OAuth2ParameterNames.STATE);
        if (cookie == null || state == null) {
            return null;   // Spring answers "authorization_request_not_found": the login fails
        }
        Jwt saved;
        try {
            saved = decoder.decode(cookie.getValue());
        } catch (JwtException e) {   // changed, expired, or signed by someone else
            log.info("GitHub login refused: the login cookie is not valid ({})", e.getMessage());
            return null;
        }
        if (!state.equals(saved.getClaimAsString("state"))) {
            log.info("GitHub login refused: the state GitHub sent back is not the one this browser started with");
            return null;
        }
        return OAuth2AuthorizationRequest.authorizationCode()
                .authorizationUri(saved.getClaimAsString("authorizationUri"))
                .clientId(saved.getClaimAsString("clientId"))
                .redirectUri(saved.getClaimAsString("redirectUri"))
                .scopes(Set.copyOf(saved.getClaimAsStringList("scopes")))
                .state(saved.getClaimAsString("state"))
                .additionalParameters(Map.copyOf(saved.getClaimAsMap("parameters")))
                .attributes(Map.copyOf(saved.getClaimAsMap("attributes")))
                .build();
    }

    @Override
    public OAuth2AuthorizationRequest removeAuthorizationRequest(HttpServletRequest request,
                                                                 HttpServletResponse response) {
        OAuth2AuthorizationRequest saved = loadAuthorizationRequest(request);
        clear(response);   // used once: a second try with the same code and state finds nothing
        return saved;
    }

    private static void clear(HttpServletResponse response) {
        response.addHeader(HttpHeaders.SET_COOKIE, cookie("", Duration.ZERO).toString());
    }

    private static ResponseCookie cookie(String value, Duration maxAge) {
        return ResponseCookie.from(NAME, value)
                .httpOnly(true)
                .secure(true)
                // Lax: still sent when GitHub redirects the browser back (a top-level GET), never with another
                // site's POST
                .sameSite("Lax")
                .path(CALLBACK_PATH)
                .maxAge(maxAge)
                .build();
    }

    private static Map<String, String> strings(Map<String, Object> values) {
        Map<String, String> copy = new LinkedHashMap<>();
        values.forEach((key, value) -> copy.put(key, String.valueOf(value)));
        return copy;
    }
}

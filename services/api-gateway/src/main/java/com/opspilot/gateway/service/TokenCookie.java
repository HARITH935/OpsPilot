package com.opspilot.gateway.service;

import com.opspilot.gateway.config.JwtProperties;
import jakarta.servlet.http.Cookie;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.http.HttpHeaders;
import org.springframework.http.ResponseCookie;
import org.springframework.security.oauth2.server.resource.web.BearerTokenResolver;
import org.springframework.security.oauth2.server.resource.web.DefaultBearerTokenResolver;
import org.springframework.stereotype.Component;
import org.springframework.web.util.WebUtils;

import java.time.Duration;

/**
 * The gateway's token in a browser cookie (architecture doc B2.4), for people who log in with GitHub. A script on
 * the page can't read it (HttpOnly), so a cross-site-scripting bug can't steal it the way it could from
 * localStorage; it only travels over HTTPS (Secure; browsers make an exception for http://localhost); and another
 * site's page can't make the browser send it with a POST (SameSite=Lax).
 *
 * <p>Also the place where Spring Security looks for a token: the Authorization header first, as before (the demo
 * users, Locust, the evals, the agent), then this cookie.
 */
@Component
public class TokenCookie implements BearerTokenResolver {

    public static final String NAME = "opspilot_token";

    private final BearerTokenResolver header = new DefaultBearerTokenResolver();   // "Authorization: Bearer <jwt>"
    private final Duration ttl;

    public TokenCookie(JwtProperties properties) {
        this.ttl = properties.ttl();
    }

    @Override
    public String resolve(HttpServletRequest request) {
        String fromHeader = header.resolve(request);
        if (fromHeader != null) {
            return fromHeader;   // a client that sends a header means that token, whatever cookies the browser adds
        }
        Cookie cookie = WebUtils.getCookie(request, NAME);
        return cookie == null || cookie.getValue().isBlank() ? null : cookie.getValue();
    }

    // Whether this request's token came from the cookie: the browser adds a cookie by itself, a header it doesn't
    public static boolean authenticatesWithCookie(HttpServletRequest request) {
        return request.getHeader(HttpHeaders.AUTHORIZATION) == null && WebUtils.getCookie(request, NAME) != null;
    }

    public void write(HttpServletResponse response, String token) {
        response.addHeader(HttpHeaders.SET_COOKIE, cookie(token, ttl).toString());   // gone when the token expires
    }

    public void clear(HttpServletResponse response) {
        response.addHeader(HttpHeaders.SET_COOKIE, cookie("", Duration.ZERO).toString());   // Max-Age=0: delete it
    }

    private static ResponseCookie cookie(String value, Duration maxAge) {
        return ResponseCookie.from(NAME, value)
                .httpOnly(true)
                .secure(true)
                .sameSite("Lax")   // sent when the user follows a link here, not with another site's form or fetch
                .path("/")
                .maxAge(maxAge)
                .build();
    }
}

package com.opspilot.gateway.service;

import com.opspilot.gateway.config.GithubLoginProperties;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.security.core.Authentication;
import org.springframework.security.core.AuthenticationException;
import org.springframework.security.oauth2.core.user.OAuth2User;
import org.springframework.security.web.authentication.AuthenticationFailureHandler;
import org.springframework.security.web.authentication.AuthenticationSuccessHandler;
import org.springframework.stereotype.Component;
import org.springframework.web.util.UriComponentsBuilder;

import java.io.IOException;
import java.util.List;
import java.util.Locale;
import java.util.Set;

/**
 * The end of a GitHub login. By now Spring Security has swapped GitHub's one-time code for an access token and asked
 * GitHub who the user is. The gateway doesn't keep GitHub's token: it issues its own JWT, exactly like a demo login,
 * with sub = github:&lt;login&gt; and the role from ADMIN_GITHUB_LOGINS (everyone else is a VIEWER), puts it in the
 * token cookie, and sends the browser on to the Command Center.
 */
@Component
public class GithubLoginHandler implements AuthenticationSuccessHandler, AuthenticationFailureHandler {

    static final String LOGIN_ATTRIBUTE = "login";   // GitHub's user name in its /user answer, e.g. "octocat"

    private static final Logger log = LoggerFactory.getLogger(GithubLoginHandler.class);

    private final TokenService tokens;
    private final TokenCookie tokenCookie;
    private final Set<String> admins;
    private final String successUrl;

    public GithubLoginHandler(TokenService tokens, TokenCookie tokenCookie, GithubLoginProperties properties) {
        this.tokens = tokens;
        this.tokenCookie = tokenCookie;
        this.admins = properties.adminLoginsLowerCase();
        this.successUrl = properties.successUrl();
    }

    @Override
    public void onAuthenticationSuccess(HttpServletRequest request, HttpServletResponse response,
                                        Authentication authentication) throws IOException {
        OAuth2User user = (OAuth2User) authentication.getPrincipal();
        String login = user.getAttribute(LOGIN_ATTRIBUTE);
        List<String> roles = rolesFor(login);
        TokenService.IssuedToken token = tokens.issue("github:" + login, roles);
        tokenCookie.write(response, token.value());
        log.info("GitHub login: github:{} {}, valid until {}", login, roles, token.expiresAt());
        response.sendRedirect(successUrl);
    }

    // GitHub said no (the user clicked "Cancel"), or the login cookie was missing, expired or didn't match: no token,
    // and the Command Center learns why from ?login=failed
    @Override
    public void onAuthenticationFailure(HttpServletRequest request, HttpServletResponse response,
                                        AuthenticationException exception) throws IOException {
        log.info("GitHub login failed: {}", exception.getMessage());
        response.sendRedirect(UriComponentsBuilder.fromUriString(successUrl).queryParam("login", "failed").build()
                .toUriString());
    }

    List<String> rolesFor(String login) {
        return admins.contains(login.toLowerCase(Locale.ROOT)) ? List.of("ADMIN") : List.of("VIEWER");
    }
}

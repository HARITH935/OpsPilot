package com.opspilot.gateway.config;

import org.springframework.boot.context.properties.ConfigurationProperties;

import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.stream.Collectors;

// "Log in with GitHub" (Phase 12.1, ADR 0022), read from gateway.github-login.* (env vars GITHUB_LOGIN_ENABLED,
// GITHUB_CLIENT_ID, GITHUB_CLIENT_SECRET, ADMIN_GITHUB_LOGINS, GITHUB_REDIRECT_URI, LOGIN_SUCCESS_URL). Off unless
// switched on, like the demo users: it needs an OAuth App registered on GitHub, which a local run or CI doesn't have.
@ConfigurationProperties(prefix = "gateway.github-login")
public record GithubLoginProperties(
        boolean enabled,
        String clientId,             // the OAuth App's public id (github.com → Settings → Developer settings)
        String clientSecret,         // its secret: never in Git (a Kubernetes Secret, sealed from Phase 5)
        List<String> adminLogins,    // these GitHub users get ADMIN; every other GitHub user gets VIEWER
        String redirectUri,          // where GitHub sends the browser back; must match the OAuth App's callback URL
        String successUrl            // where the browser goes once logged in (the Command Center, Phase 12.4)
) {

    // Spring fills {baseUrl} from the request (scheme, host, port), so one setting works on :8080 and behind Traefik
    static final String DEFAULT_REDIRECT_URI = "{baseUrl}/login/oauth2/code/{registrationId}";

    public GithubLoginProperties {
        adminLogins = adminLogins == null ? List.of() : adminLogins.stream().map(String::strip)
                .filter(login -> !login.isEmpty()).toList();
        redirectUri = redirectUri == null || redirectUri.isBlank() ? DEFAULT_REDIRECT_URI : redirectUri;
        successUrl = successUrl == null || successUrl.isBlank() ? "/" : successUrl;
        // Switched on with half the settings, every login would fail at GitHub: refuse to start instead
        if (enabled && (isBlank(clientId) || isBlank(clientSecret))) {
            throw new IllegalArgumentException("GITHUB_LOGIN_ENABLED=true needs GITHUB_CLIENT_ID and GITHUB_CLIENT_SECRET");
        }
    }

    // GitHub logins are case-insensitive (Octocat and octocat are one account), so the list is compared in lower case
    public Set<String> adminLoginsLowerCase() {
        return adminLogins.stream().map(login -> login.toLowerCase(Locale.ROOT)).collect(Collectors.toUnmodifiableSet());
    }

    private static boolean isBlank(String value) {
        return value == null || value.isBlank();
    }
}

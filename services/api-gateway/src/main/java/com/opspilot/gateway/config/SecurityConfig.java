package com.opspilot.gateway.config;

import com.opspilot.gateway.exception.SecurityProblemHandler;
import com.opspilot.gateway.service.GithubLoginHandler;
import com.opspilot.gateway.service.LoginStateCookie;
import com.opspilot.gateway.service.TokenCookie;
import com.opspilot.gateway.service.TokenService;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.security.config.ObjectPostProcessor;
import org.springframework.http.HttpMethod;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.annotation.web.configurers.AbstractHttpConfigurer;
import org.springframework.security.config.http.SessionCreationPolicy;
import org.springframework.security.core.Authentication;
import org.springframework.security.oauth2.client.OAuth2AuthorizedClient;
import org.springframework.security.oauth2.client.registration.ClientRegistrationRepository;
import org.springframework.security.oauth2.client.web.OAuth2AuthorizedClientRepository;
import org.springframework.security.oauth2.server.resource.authentication.JwtAuthenticationConverter;
import org.springframework.security.oauth2.server.resource.authentication.JwtGrantedAuthoritiesConverter;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.csrf.CsrfFilter;

import java.util.Set;

/**
 * Who may do what at the gateway (ADR 0005): reading is open, placing an order is open, changing the product catalogue
 * needs the ADMIN role. Spring Security runs as a filter in front of the routes, so a refused request never reaches
 * a service. A Bearer token, if one is sent, is always checked: a bad token is refused even on an open path.
 *
 * <p>Two ways to get a token: POST /auth/token for the demo users (sent back in the Authorization header), and
 * "Log in with GitHub" (Phase 12.1, ADR 0022; a cookie). Both are the gateway's own JWT and pass the same checks.
 */
@Configuration(proxyBeanMethods = false)
class SecurityConfig {

    // GET, HEAD, OPTIONS and TRACE only read, so a forged one can't change anything: no CSRF check (RFC 9110 "safe")
    private static final Set<String> SAFE_METHODS = Set.of("GET", "HEAD", "OPTIONS", "TRACE");

    @Bean
    SecurityFilterChain securityFilterChain(HttpSecurity http, SecurityProblemHandler problems, TokenCookie tokenCookie,
                                            ObjectProvider<ClientRegistrationRepository> github,
                                            LoginStateCookie loginState, GithubLoginHandler githubLogin)
            throws Exception {
        http
                // First matching rule wins, so the specific rules come before the catch-all
                .authorizeHttpRequests(requests -> requests
                        .requestMatchers(HttpMethod.GET, "/api/products/**").permitAll()
                        .requestMatchers(HttpMethod.HEAD, "/api/products/**").permitAll()
                        .requestMatchers("/api/products/**").hasRole("ADMIN")   // POST (and any later PUT / DELETE)
                        // Reading incidents is open; answering the plan an incident waits on (POST .../approve, .../reject,
                        // Phase 10) and anything else that writes there is for ADMIN. The agent trusts this check:
                        // it accepts requests only from the gateway (its NetworkPolicy).
                        .requestMatchers(HttpMethod.GET, "/api/incidents/**").permitAll()
                        .requestMatchers(HttpMethod.HEAD, "/api/incidents/**").permitAll()
                        .requestMatchers("/api/incidents/**").hasRole("ADMIN")
                        // "Break it yourself" (12.7, ADR 0040): anyone may look at the live lab; starting a fault needs
                        // a login, any role. The Chaos API trusts this check the same way (its NetworkPolicy).
                        .requestMatchers(HttpMethod.GET, "/api/chaos/**").permitAll()
                        .requestMatchers(HttpMethod.HEAD, "/api/chaos/**").permitAll()
                        .requestMatchers("/api/chaos/**").authenticated()
                        .requestMatchers("/auth/me").authenticated()            // "who am I?" needs someone to be
                        .anyRequest().permitAll())   // orders, payments, logins, logout, the public key, health
                // Read the token (the Authorization header, else the GitHub login's cookie: TokenCookie), check it
                // with the JwtDecoder bean (JwtConfig), take the roles
                .oauth2ResourceServer(server -> server
                        .bearerTokenResolver(tokenCookie)
                        .jwt(jwt -> jwt.jwtAuthenticationConverter(rolesFromToken()))
                        .authenticationEntryPoint(problems)
                        .accessDeniedHandler(problems)
                        // /.well-known/oauth-protected-resource (RFC 9728) tells clients how to send tokens. Spring's
                        // default also claims tokens bound to client certificates (mutual TLS): we don't do that.
                        .protectedResourceMetadata(metadata -> metadata.protectedResourceMetadataCustomizer(
                                about -> about.tlsClientCertificateBoundAccessTokens(false))))
                .exceptionHandling(errors -> errors
                        .authenticationEntryPoint(problems)   // no token where one is needed → 401
                        .accessDeniedHandler(problems))       // wrong role → 403
                // Every request brings its own token, so the gateway keeps no login sessions in memory
                .sessionManagement(sessions -> sessions.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
                // CSRF: another site's page makes the browser send a request to us, and the browser adds our cookie.
                // A token in the Authorization header is safe from that (no other site can make a browser add it).
                // The GitHub cookie is not: SameSite=Lax already keeps it off other sites' POSTs, and as a second
                // lock every write that relies on the cookie must also carry the CSRF token. Spring sends it with
                // every response as the XSRF-TOKEN cookie (readable by our own page only), the page copies it into
                // the X-XSRF-TOKEN header; another site can read neither ("double-submit cookie", ADR 0022).
                .csrf(csrf -> csrf
                        .spa()   // the XSRF-TOKEN cookie + X-XSRF-TOKEN header pair, the way a single-page app uses it
                        // Which requests need the CSRF token: writes that rely on the cookie. Set on the finished
                        // filter, because the token reader above also tells Spring's CSRF filter to skip every
                        // request that carries a token, and for us that would include the cookie (ADR 0022).
                        .withObjectPostProcessor(new ObjectPostProcessor<CsrfFilter>() {
                            @Override
                            public <O extends CsrfFilter> O postProcess(O filter) {
                                filter.setRequireCsrfProtectionMatcher(SecurityConfig::writeWithTheCookie);
                                return filter;
                            }
                        }))
                .httpBasic(AbstractHttpConfigurer::disable)
                .formLogin(AbstractHttpConfigurer::disable);
        // "Log in with GitHub", only when GITHUB_LOGIN_ENABLED=true made the client registration (GithubLoginConfig).
        // GET /oauth2/authorization/github sends the browser to GitHub; GitHub sends it back to
        // /login/oauth2/code/github, where Spring swaps the code for GitHub's token and asks GitHub who it is.
        ClientRegistrationRepository registrations = github.getIfAvailable();
        if (registrations != null) {
            http.oauth2Login(login -> login
                    .clientRegistrationRepository(registrations)
                    .authorizationEndpoint(start -> start.authorizationRequestRepository(loginState))   // no session
                    .authorizedClientRepository(new ForgetGithubTokens())
                    // A login page of our own name: Spring would otherwise generate an HTML page at /login
                    .loginPage("/oauth2/authorization/" + GithubLoginConfig.REGISTRATION_ID)
                    .successHandler(githubLogin)    // our JWT in the cookie, then on to the Command Center
                    .failureHandler(githubLogin));
        }
        return http.build();
    }

    // A write (not GET / HEAD / OPTIONS / TRACE) whose token is the browser's cookie, not an Authorization header
    // ...except /graphql: its only POSTs are queries (the agent's schema has no mutation, ADR 0025), so a forged one
    // changes nothing, and a page on another site can't read the answer (no CORS). A logged-in visitor's query
    // needs no token dance, and an anonymous one is the same request.
    static boolean writeWithTheCookie(HttpServletRequest request) {
        return !SAFE_METHODS.contains(request.getMethod()) && !request.getRequestURI().equals("/graphql")
                && TokenCookie.authenticatesWithCookie(request);
    }

    // The token's "roles" claim (["ADMIN"]) becomes the authority ROLE_ADMIN, which hasRole("ADMIN") looks for
    private static JwtAuthenticationConverter rolesFromToken() {
        JwtGrantedAuthoritiesConverter roles = new JwtGrantedAuthoritiesConverter();
        roles.setAuthoritiesClaimName(TokenService.ROLES_CLAIM);
        roles.setAuthorityPrefix("ROLE_");
        JwtAuthenticationConverter converter = new JwtAuthenticationConverter();
        converter.setJwtGrantedAuthoritiesConverter(roles);
        return converter;
    }

    // Spring would store GitHub's access token, to call GitHub for the user later. The gateway never does: it issues
    // its own JWT at login (GithubLoginHandler) and forgets GitHub's token, so a leak of the gateway can't leak them
    private static final class ForgetGithubTokens implements OAuth2AuthorizedClientRepository {

        @Override
        public <T extends OAuth2AuthorizedClient> T loadAuthorizedClient(String registrationId, Authentication user,
                                                                         HttpServletRequest request) {
            return null;
        }

        @Override
        public void saveAuthorizedClient(OAuth2AuthorizedClient client, Authentication user,
                                         HttpServletRequest request, HttpServletResponse response) {
        }

        @Override
        public void removeAuthorizedClient(String registrationId, Authentication user, HttpServletRequest request,
                                           HttpServletResponse response) {
        }
    }
}

package com.opspilot.gateway.config;

import org.springframework.boot.autoconfigure.condition.ConditionalOnBooleanProperty;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.security.config.oauth2.client.CommonOAuth2Provider;
import org.springframework.security.oauth2.client.registration.ClientRegistration;
import org.springframework.security.oauth2.client.registration.ClientRegistrationRepository;
import org.springframework.security.oauth2.client.registration.InMemoryClientRegistrationRepository;

/**
 * GitHub as a login provider, only with GITHUB_LOGIN_ENABLED=true. A "client registration" is everything the gateway
 * needs to talk OAuth2 with one provider: our client id + secret, and GitHub's addresses (where to send the browser,
 * where to swap the one-time code for an access token, where to ask who the user is). Spring Security already knows
 * GitHub's addresses (CommonOAuth2Provider), so only our own settings are added. SecurityConfig switches the login
 * on when this bean exists.
 */
@Configuration(proxyBeanMethods = false)
@ConditionalOnBooleanProperty("gateway.github-login.enabled")
class GithubLoginConfig {

    static final String REGISTRATION_ID = "github";   // the last part of /oauth2/authorization/github

    @Bean
    ClientRegistrationRepository githubClientRegistrations(GithubLoginProperties properties) {
        ClientRegistration github = CommonOAuth2Provider.GITHUB.getBuilder(REGISTRATION_ID)
                .clientId(properties.clientId())
                .clientSecret(properties.clientSecret())
                .redirectUri(properties.redirectUri())
                // read:user = read the public profile, nothing else: no e-mail, no repositories, no writing
                .scope("read:user")
                // PKCE: the gateway keeps a random secret (code_verifier) and sends only its hash to GitHub; the code
                // that comes back is only exchanged together with the secret, so a stolen code alone is useless
                .clientSettings(ClientRegistration.ClientSettings.builder().requireProofKey(true).build())
                .build();
        return new InMemoryClientRegistrationRepository(github);
    }
}

package com.opspilot.gateway.controller;

import com.opspilot.gateway.dto.MeResponse;
import com.opspilot.gateway.service.TokenCookie;
import com.opspilot.gateway.service.TokenService;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RestController;

// Who is logged in, and logging out. Works for both kinds of token: the GitHub cookie and the Authorization header.
@RestController
class SessionController {

    private final TokenCookie tokenCookie;

    SessionController(TokenCookie tokenCookie) {
        this.tokenCookie = tokenCookie;
    }

    // Needs a valid token (SecurityConfig): without one, 401 and the Command Center shows "Log in with GitHub"
    @GetMapping("/auth/me")
    MeResponse me(@AuthenticationPrincipal Jwt token) {
        return new MeResponse(token.getSubject(), token.getClaimAsStringList(TokenService.ROLES_CLAIM),
                token.getExpiresAt());
    }

    // Deletes the cookie. The token itself stays valid until it expires (at most 30 minutes): a JWT can't be taken
    // back, which is the price of a gateway that keeps no sessions (ADR 0022)
    @PostMapping("/auth/logout")
    ResponseEntity<Void> logout(HttpServletResponse response) {
        tokenCookie.clear(response);
        return ResponseEntity.noContent().build();
    }
}

package com.opspilot.gateway.dto;

import java.time.Instant;
import java.util.List;

// Answer of GET /auth/me: who the token belongs to. The Command Center can't read its own HttpOnly cookie, so it
// asks here to know whether someone is logged in and which buttons to show:
// {"subject":"github:octocat","roles":["VIEWER"],"expiresAt":"2026-12-13T12:30:00Z"}
public record MeResponse(String subject, List<String> roles, Instant expiresAt) {
}

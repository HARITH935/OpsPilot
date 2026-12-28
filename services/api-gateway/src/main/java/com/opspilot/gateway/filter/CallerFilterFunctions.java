package com.opspilot.gateway.filter;

import com.opspilot.gateway.service.ClientIpResolver;
import org.springframework.cloud.gateway.server.mvc.common.MvcUtils;
import org.springframework.web.servlet.function.HandlerFilterFunction;
import org.springframework.web.servlet.function.ServerRequest;
import org.springframework.web.servlet.function.ServerResponse;

/**
 * A gateway filter for a service that must know who is asking: {@code filters: - Caller}. It tells the service the
 * caller's name (the token's "sub", checked by Spring Security before any route) and address, as two headers.
 *
 * <p>The Chaos API needs both: "one start per person and per address every 10 minutes" (ADR 0040). It can't work them
 * out itself: the token may sit in a cookie, and the address the service sees is the gateway's.
 */
public final class CallerFilterFunctions {

    public static final String USER = "X-OpsPilot-User";
    public static final String CLIENT_IP = "X-OpsPilot-Client-Ip";

    private CallerFilterFunctions() {
    }

    public static HandlerFilterFunction<ServerResponse, ServerResponse> caller() {
        return (request, next) -> {
            ClientIpResolver addresses = MvcUtils.getApplicationContext(request).getBean(ClientIpResolver.class);
            ServerRequest signed = ServerRequest.from(request).headers(headers -> {
                headers.remove(USER);   // whatever the client wrote there itself: only the gateway says who it is
                request.principal().ifPresent(caller -> headers.set(USER, caller.getName()));
                headers.set(CLIENT_IP, addresses.clientIp(request.servletRequest()));   // set = replaces
            }).build();
            return next.handle(signed);
        };
    }
}

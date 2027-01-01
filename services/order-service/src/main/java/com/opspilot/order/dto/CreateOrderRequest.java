package com.opspilot.order.dto;

import jakarta.validation.Valid;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

import java.util.List;

// Body of POST /api/orders. No prices here on purpose: inventory prices the order (ADR 0004).
public record CreateOrderRequest(
        // A made-up guest id, never a name or an e-mail address: those don't fit this pattern
        @NotNull @Pattern(regexp = "[A-Za-z0-9_-]{1,64}", message = "must be 1-64 characters: letters, digits, - or _")
        String customerId,
        @NotEmpty @Size(max = 50) @EachSkuOnce
        @Valid List<OrderItemRequest> items   // @Valid: also check each item's own rules
) {
}

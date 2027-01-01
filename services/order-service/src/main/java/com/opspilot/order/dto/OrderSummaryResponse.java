package com.opspilot.order.dto;

import com.opspilot.order.model.Order;
import com.opspilot.order.model.OrderStatus;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

// One row of GET /api/orders. No items on purpose: loading each order's items would cost one extra query per order (N+1).
// And no customer id: anyone can ask for this list.
public record OrderSummaryResponse(
        UUID id,
        OrderStatus status,
        BigDecimal totalAmount,
        Instant createdAt
) {

    public static OrderSummaryResponse from(Order order) {
        return new OrderSummaryResponse(
                order.getId(), order.getStatus(), order.getTotalAmount(), order.getCreatedAt());
    }
}

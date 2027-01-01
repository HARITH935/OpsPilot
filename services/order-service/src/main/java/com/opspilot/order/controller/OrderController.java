package com.opspilot.order.controller;

import com.opspilot.order.dto.CreateOrderRequest;
import com.opspilot.order.dto.CreateOrderResponse;
import com.opspilot.order.dto.OrderResponse;
import com.opspilot.order.dto.OrderSummaryResponse;
import com.opspilot.order.dto.PageResponse;
import com.opspilot.order.exception.OrderNotFoundException;
import com.opspilot.order.model.OrderStatus;
import com.opspilot.order.service.CreateOrderResult;
import com.opspilot.order.service.OrderService;
import jakarta.validation.Valid;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.Pattern;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.net.URI;
import java.util.UUID;

@RestController
@RequestMapping("/api/orders")
public class OrderController {

    static final String KEY_PATTERN = "[A-Za-z0-9._:-]{1,128}";   // as long as the column (V4__longer_idempotency_keys.sql)
    static final String KEY_MESSAGE = "must be 1-128 characters: letters, digits, - _ . or :";

    private final OrderService orderService;

    public OrderController(OrderService orderService) {
        this.orderService = orderService;
    }

    // 202 Accepted (not 201 Created): the order is stored, but stock and payment are still being processed
    @PostMapping
    public ResponseEntity<CreateOrderResponse> createOrder(
            @RequestHeader(name = "Idempotency-Key", required = false)
            @Pattern(regexp = KEY_PATTERN, message = KEY_MESSAGE) String idempotencyKey,
            @Valid @RequestBody CreateOrderRequest request) {
        CreateOrderResult result = orderService.createOrder(request, idempotencyKey);

        // Relative URL: stays correct behind the gateway / ingress, whatever the public host name is
        URI location = URI.create("/api/orders/" + result.orderId());
        ResponseEntity.BodyBuilder response = ResponseEntity.accepted().location(location);
        if (result.replayed()) {
            response.header("Idempotent-Replayed", "true");   // tells the client: nothing new was created
        }
        return response.body(new CreateOrderResponse(result.orderId(), result.status()));
    }

    @GetMapping("/{id}")
    public OrderResponse getOrder(@PathVariable String id) {
        return orderService.getOrder(orderId(id));
    }

    // GET /api/orders?status=PENDING&page=0&size=20 — every parameter is optional
    @GetMapping
    public PageResponse<OrderSummaryResponse> listOrders(
            @RequestParam(required = false) OrderStatus status,
            @RequestParam(defaultValue = "0") @Min(0) int page,
            @RequestParam(defaultValue = "20") @Min(1) @Max(100) int size) {   // cap the page size: no "give me everything"
        return orderService.listOrders(status, page, size);
    }

    // A mistyped order number is the number of no order: 404 like any other unknown one. With a UUID parameter above,
    // Spring would answer 400, as if the request itself were broken
    private static UUID orderId(String text) {
        try {
            return UUID.fromString(text);
        } catch (IllegalArgumentException notAnOrderNumber) {
            throw new OrderNotFoundException(text);
        }
    }
}

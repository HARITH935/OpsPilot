package com.opspilot.order.service;

import com.opspilot.events.OrderCancelled;
import com.opspilot.events.OrderConfirmed;
import com.opspilot.events.OrderCreated;
import com.opspilot.events.PaymentCompleted;
import com.opspilot.events.PaymentFailed;
import com.opspilot.events.RefundRequested;
import com.opspilot.events.StockRejected;
import com.opspilot.events.StockReserved;
import com.opspilot.messaging.consumer.ProcessedEvents;
import com.opspilot.messaging.outbox.OutboxWriter;
import com.opspilot.order.dto.CreateOrderRequest;
import com.opspilot.order.dto.OrderResponse;
import com.opspilot.order.dto.OrderSummaryResponse;
import com.opspilot.order.dto.PageResponse;
import com.opspilot.order.exception.IdempotencyKeyReusedException;
import com.opspilot.order.exception.OrderNotFoundException;
import com.opspilot.order.model.Order;
import com.opspilot.order.model.OrderStatus;
import com.opspilot.order.repository.OrderRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionOperations;

import java.math.BigDecimal;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import java.util.stream.Collectors;

@Service
public class OrderService {

    private static final Logger log = LoggerFactory.getLogger(OrderService.class);

    static final String PAYMENT_FAILED = "PAYMENT_FAILED";   // cancel reason; the provider's own reason stays in payment
    static final String TIMEOUT = "TIMEOUT";                 // cancel reason when the saga took too long (SagaTimeoutJob)

    private final OrderRepository orderRepository;
    private final OutboxWriter outbox;
    private final ProcessedEvents processedEvents;
    private final TransactionOperations transactions;
    private final SagaMetrics sagaMetrics;

    public OrderService(OrderRepository orderRepository, OutboxWriter outbox, ProcessedEvents processedEvents,
                        TransactionOperations transactions, SagaMetrics sagaMetrics) {
        this.orderRepository = orderRepository;
        this.outbox = outbox;
        this.processedEvents = processedEvents;
        this.transactions = transactions;   // Spring Boot provides a TransactionTemplate: "run this block in a transaction"
        this.sagaMetrics = sagaMetrics;
    }

    /**
     * Creates an order. With an Idempotency-Key, a retry of the same request returns the original order
     * instead of creating a second one; reusing the key for a different request throws IdempotencyKeyReusedException.
     * Deliberately not @Transactional: the insert runs in its own transaction so a duplicate-key failure can be caught here.
     */
    public CreateOrderResult createOrder(CreateOrderRequest request, String idempotencyKey) {
        if (idempotencyKey == null) {
            return transactions.execute(tx -> insert(request, null, null));
        }

        String fingerprint = RequestFingerprint.of(request);
        Optional<CreateOrderResult> replay = findReplay(idempotencyKey, fingerprint);
        if (replay.isPresent()) {
            return replay.get();
        }

        try {
            return transactions.execute(tx -> insert(request, idempotencyKey, fingerprint));
        } catch (DataIntegrityViolationException e) {
            // Race: two requests with this key both found nothing and both inserted; the unique constraint let one win
            log.info("Idempotency-Key {} was used concurrently; returning the order that won", idempotencyKey);
            return findReplay(idempotencyKey, fingerprint).orElseThrow(() -> e);
        }
    }

    /**
     * StockReserved from inventory: copy its unit prices and total onto the order (ADR 0004). The status is left
     * alone: the payment result decides it, and it may even have been applied already (it comes on another topic).
     * Handled once per event: the duplicate mark is saved in the same transaction.
     */
    public void onStockReserved(UUID eventId, StockReserved reserved) {
        transactions.executeWithoutResult(tx -> {
            if (!processedEvents.markProcessed(eventId)) {
                log.info("Event {} for order {} was already handled, skipping the duplicate", eventId, reserved.orderId());
                return;
            }
            Order order = orderRepository.findWithItemsById(reserved.orderId())
                    .orElseThrow(() -> new OrderNotFoundException(reserved.orderId()));
            Map<String, BigDecimal> prices = reserved.items().stream()
                    .collect(Collectors.toMap(StockReserved.Item::sku, StockReserved.Item::unitPrice));
            order.price(prices, reserved.totalAmount());   // saved at commit (JPA notices the change)
            log.info("Order {} priced by inventory: total {}", order.getId(), reserved.totalAmount());
        });
    }

    /**
     * StockRejected from inventory: the order can't be fulfilled, so it is cancelled with inventory's reason and
     * OrderCancelled is announced (via the outbox, same transaction). Handled once per event.
     * Too late if the saga timeout cancelled the order first: then nothing changes.
     */
    public void onStockRejected(UUID eventId, StockRejected rejected) {
        Order cancelled = transactions.execute(tx -> {   // the order whose saga ended here, or null
            if (!processedEvents.markProcessed(eventId)) {
                log.info("Event {} for order {} was already handled, skipping the duplicate", eventId, rejected.orderId());
                return null;
            }
            Order order = orderRepository.findById(rejected.orderId())
                    .orElseThrow(() -> new OrderNotFoundException(rejected.orderId()));
            if (order.getStatus() == OrderStatus.CANCELLED) {
                log.info("Order {} was already cancelled ({}), ignoring the late StockRejected",
                        order.getId(), order.getCancelReason());
                return null;
            }
            order.cancel(rejected.reason());
            outbox.write(new OrderCancelled(order.getId(), rejected.reason()));
            log.info("Order {} cancelled: {} is {}", order.getId(), rejected.sku(), rejected.reason());
            return order;
        });
        if (cancelled != null) {
            sagaMetrics.ended(cancelled);   // after the commit: a change that was rolled back is never counted
        }
    }

    /**
     * PaymentCompleted from payment: the order is CONFIRMED and OrderConfirmed is announced (via the outbox, same
     * transaction). Handled once per event.
     * Too late if the saga timeout cancelled the order first: the order stays cancelled, and the money taken for it
     * must go back, so RefundRequested is announced instead (same transaction; payment refunds it, ADR 0006).
     */
    public void onPaymentCompleted(UUID eventId, PaymentCompleted completed) {
        Order confirmed = transactions.execute(tx -> {   // the order whose saga ended here, or null
            if (!processedEvents.markProcessed(eventId)) {
                log.info("Event {} for order {} was already handled, skipping the duplicate", eventId, completed.orderId());
                return null;
            }
            Order order = orderRepository.findById(completed.orderId())
                    .orElseThrow(() -> new OrderNotFoundException(completed.orderId()));
            if (order.getStatus() == OrderStatus.CANCELLED) {
                outbox.write(new RefundRequested(order.getId(), completed.paymentId()));
                log.warn("Order {} was already cancelled ({}), but payment {} of {} completed: asking for a refund",
                        order.getId(), order.getCancelReason(), completed.paymentId(), completed.amount());
                return null;   // its saga already ended, counted when it was cancelled
            }
            order.confirm();
            outbox.write(new OrderConfirmed(order.getId()));
            log.info("Order {} confirmed: payment {} of {} completed", order.getId(), completed.paymentId(), completed.amount());
            return order;
        });
        if (confirmed != null) {
            sagaMetrics.ended(confirmed);
        }
    }

    /**
     * PaymentFailed from payment: the order is CANCELLED with reason PAYMENT_FAILED and OrderCancelled is announced.
     * Inventory releases the held stock on its own, when it reads the same PaymentFailed. Handled once per event.
     * Too late if the saga timeout cancelled the order first: then nothing changes.
     */
    public void onPaymentFailed(UUID eventId, PaymentFailed failed) {
        Order cancelled = transactions.execute(tx -> {   // the order whose saga ended here, or null
            if (!processedEvents.markProcessed(eventId)) {
                log.info("Event {} for order {} was already handled, skipping the duplicate", eventId, failed.orderId());
                return null;
            }
            Order order = orderRepository.findById(failed.orderId())
                    .orElseThrow(() -> new OrderNotFoundException(failed.orderId()));
            if (order.getStatus() == OrderStatus.CANCELLED) {
                log.info("Order {} was already cancelled ({}), ignoring the late PaymentFailed",
                        order.getId(), order.getCancelReason());
                return null;
            }
            order.cancel(PAYMENT_FAILED);
            outbox.write(new OrderCancelled(order.getId(), PAYMENT_FAILED));
            log.info("Order {} cancelled: payment {} failed ({})", order.getId(), failed.paymentId(), failed.reason());
            return order;
        });
        if (cancelled != null) {
            sagaMetrics.ended(cancelled);
        }
    }

    /**
     * Called by SagaTimeoutJob for an order that has been PENDING too long: it is cancelled with reason TIMEOUT and
     * OrderCancelled is announced, so inventory releases any stock it still holds. Returns false if the order was
     * decided after the job found it. If someone else changes the order before this commits (a payment result,
     * another copy of the job), the order's @Version makes this fail with OptimisticLockingFailureException.
     */
    public boolean cancelTimedOut(UUID orderId) {
        Order cancelled = transactions.execute(tx -> {   // the order whose saga ended here, or null
            Order order = orderRepository.findById(orderId).orElseThrow(() -> new OrderNotFoundException(orderId));
            if (order.getStatus() != OrderStatus.PENDING) {
                return null;
            }
            order.cancel(TIMEOUT);
            outbox.write(new OrderCancelled(order.getId(), TIMEOUT));
            log.info("Order {} cancelled: still PENDING since {} (saga timeout)", order.getId(), order.getCreatedAt());
            return order;
        });
        if (cancelled == null) {
            return false;
        }
        sagaMetrics.ended(cancelled);
        return true;
    }

    @Transactional(readOnly = true)   // read-only: no dirty checking, and the items can be read while mapping
    public OrderResponse getOrder(UUID id) {
        return orderRepository.findWithItemsById(id)
                .map(OrderResponse::from)
                .orElseThrow(() -> new OrderNotFoundException(id));
    }

    @Transactional(readOnly = true)
    public PageResponse<OrderSummaryResponse> listOrders(OrderStatus status, int page, int size) {
        // Newest first; the id breaks ties so pages stay stable when two orders share a timestamp
        PageRequest pageable = PageRequest.of(page, size, Sort.by(Sort.Direction.DESC, "createdAt", "id"));
        Page<Order> orders = status == null
                ? orderRepository.findAll(pageable)
                : orderRepository.findByStatus(status, pageable);
        return PageResponse.from(orders.map(OrderSummaryResponse::from));
    }

    private CreateOrderResult insert(CreateOrderRequest request, String idempotencyKey, String fingerprint) {
        Order order = new Order(request.customerId(), idempotencyKey, fingerprint);
        request.items().forEach(item -> order.addItem(item.sku(), item.qty()));
        orderRepository.saveAndFlush(order);   // flush now, so a duplicate key fails here — inside the try/catch above
        // Same transaction as the order (transactional outbox): both are saved, or neither. Inventory reacts to it.
        outbox.write(new OrderCreated(order.getId(), order.getCustomerId(), order.getItems().stream()
                .map(item -> new OrderCreated.Item(item.getSku(), item.getQty()))
                .toList()));

        log.info("Order {} created for customer {} with {} item(s)",
                order.getId(), shortened(order.getCustomerId()), order.getItems().size());
        return new CreateOrderResult(order.getId(), order.getStatus(), false);
    }

    // Logs are kept and read by others: the first 8 characters are enough to tell two customers apart
    private static String shortened(String customerId) {
        return customerId.length() <= 8 ? customerId : customerId.substring(0, 8) + "...";
    }

    private Optional<CreateOrderResult> findReplay(String idempotencyKey, String fingerprint) {
        return orderRepository.findByIdempotencyKey(idempotencyKey).map(existing -> {
            if (!existing.getRequestFingerprint().equals(fingerprint)) {
                throw new IdempotencyKeyReusedException(idempotencyKey);
            }
            return new CreateOrderResult(existing.getId(), existing.getStatus(), true);
        });
    }
}

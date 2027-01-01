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
import com.opspilot.order.dto.OrderItemRequest;
import com.opspilot.order.dto.OrderResponse;
import com.opspilot.order.dto.OrderSummaryResponse;
import com.opspilot.order.dto.PageResponse;
import com.opspilot.order.exception.IdempotencyKeyReusedException;
import com.opspilot.order.exception.OrderNotFoundException;
import com.opspilot.order.model.Order;
import com.opspilot.order.model.OrderStatus;
import com.opspilot.order.repository.OrderRepository;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.boot.test.system.CapturedOutput;
import org.springframework.boot.test.system.OutputCaptureExtension;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageImpl;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Pageable;
import org.springframework.data.domain.Sort;
import org.springframework.transaction.support.TransactionOperations;

import java.math.BigDecimal;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.assertj.core.groups.Tuple.tuple;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.verifyNoMoreInteractions;
import static org.mockito.Mockito.when;

// Pure unit test: the repository, the outbox and the duplicate check are Mockito mocks: no Spring, database or Kafka
@ExtendWith(MockitoExtension.class)
class OrderServiceTest {

    private static final CreateOrderRequest REQUEST = new CreateOrderRequest("c-1", List.of(
            new OrderItemRequest("SKU-1", 2),
            new OrderItemRequest("SKU-2", 1)));

    @Mock
    private OrderRepository orderRepository;

    @Mock
    private OutboxWriter outbox;

    @Mock
    private ProcessedEvents processedEvents;

    @Mock
    private SagaMetrics sagaMetrics;   // what it records: SagaMetricsTest

    private OrderService orderService;

    @BeforeEach
    void setUp() {
        // withoutTransaction(): just runs the code — there is no database in this test
        orderService = new OrderService(orderRepository, outbox, processedEvents, TransactionOperations.withoutTransaction(),
                sagaMetrics);
    }

    @Test
    void createOrderWithoutKeySavesPendingOrderWithAllItems() {
        CreateOrderResult result = orderService.createOrder(REQUEST, null);

        ArgumentCaptor<Order> saved = ArgumentCaptor.forClass(Order.class);   // catches the Order given to saveAndFlush()
        verify(orderRepository).saveAndFlush(saved.capture());
        assertThat(saved.getValue().getId()).isEqualTo(result.orderId());
        assertThat(saved.getValue().getStatus()).isEqualTo(OrderStatus.PENDING);
        assertThat(saved.getValue().getIdempotencyKey()).isNull();
        assertThat(saved.getValue().getItems())
                .extracting("sku", "qty")
                .containsExactly(tuple("SKU-1", 2), tuple("SKU-2", 1));
        assertThat(result.replayed()).isFalse();
        verify(orderRepository, never()).findByIdempotencyKey(any());
    }

    @Test
    void createOrderWritesOrderCreatedToTheOutbox() {
        CreateOrderResult result = orderService.createOrder(REQUEST, null);

        verify(outbox).write(new OrderCreated(result.orderId(), "c-1", List.of(
                new OrderCreated.Item("SKU-1", 2),
                new OrderCreated.Item("SKU-2", 1))));
    }

    @Test
    void createOrderWithNewKeyStoresKeyAndFingerprint() {
        when(orderRepository.findByIdempotencyKey("key-1")).thenReturn(Optional.empty());

        CreateOrderResult result = orderService.createOrder(REQUEST, "key-1");

        ArgumentCaptor<Order> saved = ArgumentCaptor.forClass(Order.class);
        verify(orderRepository).saveAndFlush(saved.capture());
        assertThat(saved.getValue().getIdempotencyKey()).isEqualTo("key-1");
        assertThat(saved.getValue().getRequestFingerprint()).isEqualTo(RequestFingerprint.of(REQUEST));
        assertThat(result.replayed()).isFalse();
    }

    @Test
    void sameKeyAndSameRequestReturnsTheOriginalOrderWithoutSaving() {
        Order original = new Order("c-1", "key-1", RequestFingerprint.of(REQUEST));
        when(orderRepository.findByIdempotencyKey("key-1")).thenReturn(Optional.of(original));

        CreateOrderResult result = orderService.createOrder(REQUEST, "key-1");

        assertThat(result.orderId()).isEqualTo(original.getId());
        assertThat(result.replayed()).isTrue();
        verify(orderRepository, never()).saveAndFlush(any());
        verify(outbox, never()).write(any());   // the original order's event was already written: no second one
    }

    @Test
    void sameKeyWithADifferentRequestIsRejected() {
        Order original = new Order("c-1", "key-1", "fingerprint-of-another-request");
        when(orderRepository.findByIdempotencyKey("key-1")).thenReturn(Optional.of(original));

        assertThatThrownBy(() -> orderService.createOrder(REQUEST, "key-1"))
                .isInstanceOf(IdempotencyKeyReusedException.class);
        verify(orderRepository, never()).saveAndFlush(any());
    }

    @Test
    void losingAConcurrentRaceReturnsTheWinnersOrder() {
        Order winner = new Order("c-1", "key-1", RequestFingerprint.of(REQUEST));
        when(orderRepository.findByIdempotencyKey("key-1"))
                .thenReturn(Optional.empty())        // 1st look: the other request hasn't committed yet
                .thenReturn(Optional.of(winner));    // after our insert failed: the other request's order
        when(orderRepository.saveAndFlush(any())).thenThrow(new DataIntegrityViolationException("duplicate key"));

        CreateOrderResult result = orderService.createOrder(REQUEST, "key-1");

        assertThat(result.orderId()).isEqualTo(winner.getId());
        assertThat(result.replayed()).isTrue();
        verify(outbox, never()).write(any());   // only the winner's order has an event
    }

    @Test
    void stockReservedPricesTheOrder() {
        UUID eventId = UUID.randomUUID();
        Order order = new Order("c-1");
        order.addItem("SKU-1", 2);
        when(processedEvents.markProcessed(eventId)).thenReturn(true);
        when(orderRepository.findWithItemsById(order.getId())).thenReturn(Optional.of(order));

        orderService.onStockReserved(eventId, new StockReserved(order.getId(),
                List.of(new StockReserved.Item("SKU-1", 2, new BigDecimal("89.99"))), new BigDecimal("179.98")));

        assertThat(order.getTotalAmount()).isEqualTo(new BigDecimal("179.98"));
        assertThat(order.getItems().get(0).getUnitPrice()).isEqualTo(new BigDecimal("89.99"));
        assertThat(order.getStatus()).isEqualTo(OrderStatus.PENDING);
        verifyNoInteractions(outbox);   // nothing to announce yet: payment reacts to inventory's event directly
    }

    @Test
    void stockRejectedCancelsTheOrderAndAnnouncesIt() {
        UUID eventId = UUID.randomUUID();
        Order order = new Order("c-1");
        when(processedEvents.markProcessed(eventId)).thenReturn(true);
        when(orderRepository.findById(order.getId())).thenReturn(Optional.of(order));

        orderService.onStockRejected(eventId, new StockRejected(order.getId(), "SKU-10", "OUT_OF_STOCK"));

        assertThat(order.getStatus()).isEqualTo(OrderStatus.CANCELLED);
        assertThat(order.getCancelReason()).isEqualTo("OUT_OF_STOCK");
        verify(outbox).write(new OrderCancelled(order.getId(), "OUT_OF_STOCK"));
        verify(sagaMetrics).ended(order);   // the saga ended here
    }

    @Test
    void aDuplicateInventoryEventChangesNothing() {
        UUID eventId = UUID.randomUUID();
        UUID orderId = UUID.randomUUID();
        when(processedEvents.markProcessed(eventId)).thenReturn(false);   // handled before

        orderService.onStockRejected(eventId, new StockRejected(orderId, "SKU-10", "OUT_OF_STOCK"));
        orderService.onStockReserved(eventId, new StockReserved(orderId, List.of(), BigDecimal.ONE));

        verifyNoInteractions(orderRepository, outbox, sagaMetrics);   // nothing ended twice
    }

    @Test
    void paymentCompletedConfirmsTheOrderAndAnnouncesIt() {
        UUID eventId = UUID.randomUUID();
        Order order = new Order("c-1");
        when(processedEvents.markProcessed(eventId)).thenReturn(true);
        when(orderRepository.findById(order.getId())).thenReturn(Optional.of(order));

        orderService.onPaymentCompleted(eventId, new PaymentCompleted(order.getId(), UUID.randomUUID(), BigDecimal.TEN));

        assertThat(order.getStatus()).isEqualTo(OrderStatus.CONFIRMED);
        verify(outbox).write(new OrderConfirmed(order.getId()));
        verify(sagaMetrics).ended(order);
    }

    @Test
    void paymentFailedCancelsTheOrderAndAnnouncesIt() {
        UUID eventId = UUID.randomUUID();
        Order order = new Order("c-1");
        when(processedEvents.markProcessed(eventId)).thenReturn(true);
        when(orderRepository.findById(order.getId())).thenReturn(Optional.of(order));

        orderService.onPaymentFailed(eventId,
                new PaymentFailed(order.getId(), UUID.randomUUID(), BigDecimal.TEN, "PROVIDER_ERROR"));

        assertThat(order.getStatus()).isEqualTo(OrderStatus.CANCELLED);
        assertThat(order.getCancelReason()).isEqualTo("PAYMENT_FAILED");
        verify(outbox).write(new OrderCancelled(order.getId(), "PAYMENT_FAILED"));
        verify(sagaMetrics).ended(order);
    }

    @Test
    void aDuplicatePaymentEventChangesNothing() {
        UUID eventId = UUID.randomUUID();
        UUID orderId = UUID.randomUUID();
        when(processedEvents.markProcessed(eventId)).thenReturn(false);   // handled before

        orderService.onPaymentCompleted(eventId, new PaymentCompleted(orderId, UUID.randomUUID(), BigDecimal.TEN));
        orderService.onPaymentFailed(eventId, new PaymentFailed(orderId, UUID.randomUUID(), BigDecimal.TEN, "X"));

        verifyNoInteractions(orderRepository, outbox, sagaMetrics);
    }

    @Test
    void aPaymentForAnUnknownOrderFails() {   // the error handler retries it, then parks it in payments.events.dlq
        UUID eventId = UUID.randomUUID();
        UUID orderId = UUID.randomUUID();
        when(processedEvents.markProcessed(eventId)).thenReturn(true);
        when(orderRepository.findById(orderId)).thenReturn(Optional.empty());

        assertThatThrownBy(() -> orderService.onPaymentCompleted(eventId,
                new PaymentCompleted(orderId, UUID.randomUUID(), BigDecimal.TEN)))
                .isInstanceOf(OrderNotFoundException.class);
        verifyNoInteractions(outbox, sagaMetrics);
    }

    @Test
    void aTimedOutOrderIsCancelledAndAnnounced() {
        Order order = new Order("c-1");
        when(orderRepository.findById(order.getId())).thenReturn(Optional.of(order));

        assertThat(orderService.cancelTimedOut(order.getId())).isTrue();

        assertThat(order.getStatus()).isEqualTo(OrderStatus.CANCELLED);
        assertThat(order.getCancelReason()).isEqualTo("TIMEOUT");
        verify(outbox).write(new OrderCancelled(order.getId(), "TIMEOUT"));   // inventory releases the stock on it
        verify(sagaMetrics).ended(order);
    }

    @Test
    void anOrderDecidedAfterTheTimeoutJobFoundItIsLeftAlone() {
        Order order = new Order("c-1");
        order.confirm();   // the payment result was applied in between
        when(orderRepository.findById(order.getId())).thenReturn(Optional.of(order));

        assertThat(orderService.cancelTimedOut(order.getId())).isFalse();

        assertThat(order.getStatus()).isEqualTo(OrderStatus.CONFIRMED);
        verifyNoInteractions(outbox, sagaMetrics);   // counted once, when it was confirmed
    }

    @Test
    void aPaymentCompletedAfterTheTimeoutAsksForARefund() {
        UUID eventId = UUID.randomUUID();
        UUID paymentId = UUID.randomUUID();
        Order order = new Order("c-1");
        order.cancel("TIMEOUT");
        when(processedEvents.markProcessed(eventId)).thenReturn(true);
        when(orderRepository.findById(order.getId())).thenReturn(Optional.of(order));

        // No exception: so no retries and no dead-letter topic for an event that can never be applied
        orderService.onPaymentCompleted(eventId, new PaymentCompleted(order.getId(), paymentId, BigDecimal.TEN));

        assertThat(order.getStatus()).isEqualTo(OrderStatus.CANCELLED);   // stays cancelled, not confirmed
        assertThat(order.getCancelReason()).isEqualTo("TIMEOUT");
        verify(outbox).write(new RefundRequested(order.getId(), paymentId));   // the money goes back
        verifyNoMoreInteractions(outbox);   // and no OrderConfirmed
        verifyNoInteractions(sagaMetrics);   // its saga ended at the timeout and was counted then
    }

    @Test
    void aFailureThatArrivesAfterTheTimeoutChangesNothing() {
        Order order = new Order("c-1");
        order.cancel("TIMEOUT");
        when(processedEvents.markProcessed(any())).thenReturn(true);
        when(orderRepository.findById(order.getId())).thenReturn(Optional.of(order));

        orderService.onPaymentFailed(UUID.randomUUID(),
                new PaymentFailed(order.getId(), UUID.randomUUID(), BigDecimal.TEN, "PROVIDER_ERROR"));
        orderService.onStockRejected(UUID.randomUUID(), new StockRejected(order.getId(), "SKU-10", "OUT_OF_STOCK"));

        assertThat(order.getCancelReason()).isEqualTo("TIMEOUT");   // the first reason stays
        verifyNoInteractions(outbox, sagaMetrics);   // OrderCancelled was already sent once, by the timeout
    }

    @Test
    void listOrdersFiltersByStatusNewestFirst() {
        Order order = new Order("c-1");
        when(orderRepository.findByStatus(eq(OrderStatus.PENDING), any(Pageable.class)))
                .thenReturn(new PageImpl<>(List.of(order), PageRequest.of(0, 20), 1));

        PageResponse<OrderSummaryResponse> page = orderService.listOrders(OrderStatus.PENDING, 0, 20);

        ArgumentCaptor<Pageable> pageable = ArgumentCaptor.forClass(Pageable.class);
        verify(orderRepository).findByStatus(eq(OrderStatus.PENDING), pageable.capture());
        assertThat(pageable.getValue().getSort().getOrderFor("createdAt").getDirection())
                .isEqualTo(Sort.Direction.DESC);
        assertThat(page.content()).extracting(OrderSummaryResponse::id).containsExactly(order.getId());
        assertThat(page.totalElements()).isEqualTo(1);
    }

    @Test
    void listOrdersWithoutStatusReturnsAllOrders() {
        when(orderRepository.findAll(any(Pageable.class))).thenReturn(Page.empty());

        orderService.listOrders(null, 0, 20);

        verify(orderRepository).findAll(any(Pageable.class));
        verify(orderRepository, never()).findByStatus(any(), any());
    }

    @Test
    @ExtendWith(OutputCaptureExtension.class)
    void theLogShowsOnlyTheBeginningOfACustomerId(CapturedOutput output) {
        CreateOrderRequest request = new CreateOrderRequest("guest-abc123def456", List.of(new OrderItemRequest("SKU-1", 1)));

        orderService.createOrder(request, null);

        assertThat(output).contains("created for customer guest-ab... with 1 item(s)").doesNotContain("guest-abc");
    }

    @Test
    void getOrderReturnsTheOrderAsAResponse() {
        Order order = new Order("c-1");
        order.addItem("SKU-1", 2);
        when(orderRepository.findWithItemsById(order.getId())).thenReturn(Optional.of(order));

        OrderResponse response = orderService.getOrder(order.getId());

        assertThat(response.id()).isEqualTo(order.getId());
        assertThat(response.status()).isEqualTo(OrderStatus.PENDING);
        assertThat(response.totalAmount()).isNull();   // not priced yet — inventory prices it in the saga (ADR 0004)
        assertThat(response.items()).extracting("sku", "qty").containsExactly(tuple("SKU-1", 2));
    }

    @Test
    void getOrderThrowsWhenTheOrderDoesNotExist() {
        UUID id = UUID.randomUUID();
        when(orderRepository.findWithItemsById(id)).thenReturn(Optional.empty());

        assertThatThrownBy(() -> orderService.getOrder(id))
                .isInstanceOf(OrderNotFoundException.class)
                .hasMessageContaining(id.toString());
    }
}

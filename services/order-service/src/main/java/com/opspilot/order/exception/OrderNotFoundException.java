package com.opspilot.order.exception;

import java.util.UUID;

public class OrderNotFoundException extends RuntimeException {

    public OrderNotFoundException(UUID id) {
        this(id.toString());
    }

    public OrderNotFoundException(String id) {   // as the client wrote it: it may not be a number of ours at all
        super("Order " + id + " does not exist");
    }
}

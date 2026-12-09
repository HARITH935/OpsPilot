package com.opspilot.order.exception;

/**
 * A failure made on purpose by a chaos flag (ADR 0018). Not handled specially: GlobalExceptionHandler's last resort
 * logs it and answers 500 "Unexpected error", exactly as it would for a real bug.
 */
public class InjectedFaultException extends RuntimeException {

    public InjectedFaultException(String flag) {
        super("Injected fault (" + flag + ")");
    }
}

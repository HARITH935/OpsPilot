package com.opspilot.order.dto;

import jakarta.validation.Constraint;
import jakarta.validation.ConstraintValidator;
import jakarta.validation.ConstraintValidatorContext;
import jakarta.validation.Payload;

import java.lang.annotation.Retention;
import java.lang.annotation.RetentionPolicy;
import java.util.HashSet;
import java.util.List;
import java.util.Objects;
import java.util.Set;

/**
 * Our own validation rule, used like @NotEmpty: no product on two lines of one order. "2 of it, and 3 of it" may be a
 * mistake or may mean 5, so the client has to say which.
 */
@Retention(RetentionPolicy.RUNTIME)
@Constraint(validatedBy = EachSkuOnce.Validator.class)
public @interface EachSkuOnce {

    String message() default "must list each product only once";

    Class<?>[] groups() default {};   // these two are required by Bean Validation, unused here

    Class<? extends Payload>[] payload() default {};

    class Validator implements ConstraintValidator<EachSkuOnce, List<OrderItemRequest>> {

        @Override
        public boolean isValid(List<OrderItemRequest> items, ConstraintValidatorContext context) {
            if (items == null) {
                return true;   // @NotEmpty's business
            }
            Set<String> seen = new HashSet<>();
            return items.stream().filter(Objects::nonNull).map(OrderItemRequest::sku).filter(Objects::nonNull)
                    .allMatch(seen::add);   // add is false for one that is already there
        }
    }
}

package com.opspilot.web;

import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.Import;
import org.springframework.web.ErrorResponse;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;

import java.util.List;

/**
 * What a service gets by importing this class: the version header and the request's number in its log
 * (RequestInfoFilter), a code and that number in every error (ErrorFields), and 503 when the database is gone
 * (DatabaseDownHandler). The service must set spring.application.version.
 */
@Configuration(proxyBeanMethods = false)
@Import({RequestInfoFilter.class, DatabaseDownHandler.class})   // as beans
public class WebConfiguration implements WebMvcConfigurer {

    @Override
    public void addErrorResponseInterceptors(List<ErrorResponse.Interceptor> interceptors) {
        interceptors.add(new ErrorFields());
    }
}

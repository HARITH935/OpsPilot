package com.opspilot.gateway.config;

import com.opspilot.web.ErrorFields;
import org.springframework.context.annotation.Configuration;
import org.springframework.web.ErrorResponse;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;

import java.util.List;

// "code" and "requestId" in the gateway's own errors, as in the services'. The errors written before Spring MVC
// (401, 403, 429) get them in ProblemResponses
@Configuration(proxyBeanMethods = false)
class WebConfig implements WebMvcConfigurer {

    @Override
    public void addErrorResponseInterceptors(List<ErrorResponse.Interceptor> interceptors) {
        interceptors.add(new ErrorFields());
    }
}

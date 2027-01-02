package com.opspilot.gateway.config;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.CacheControl;
import org.springframework.web.servlet.config.annotation.ResourceHandlerRegistry;
import org.springframework.web.servlet.config.annotation.ViewControllerRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;

import java.util.List;

/**
 * Hands out the shop's website (built by `make web`) at the gateway's own address. Pages and /api then have the same
 * origin: the browser lets them talk to each other without any extra permission (CORS), and no other site may join in.
 *
 * <p>Only Docker Compose sets gateway.website.folder. Anywhere else this class doesn't exist, and a path that is no
 * route is a plain 404 as before: on Kubernetes the Command Center has a server of its own (ADR 0041).
 */
@Configuration(proxyBeanMethods = false)
@ConditionalOnProperty("gateway.website.folder")
class WebsiteConfig implements WebMvcConfigurer {

    // The first page, the shop and OpsPilot: each is a folder with an index.html
    private static final List<String> PAGES = List.of("/", "/shop/", "/opspilot/");

    private final String folder;

    WebsiteConfig(@Value("${gateway.website.folder}") String folder) {
        this.folder = folder;
    }

    // Every file in the folder under its own name. Routes, health and metrics come first; this is asked last
    @Override
    public void addResourceHandlers(ResourceHandlerRegistry registry) {
        registry.addResourceHandler("/**")
                .addResourceLocations("file:" + folder + "/")
                // "ask each time whether it has changed": after the next `make web` it has. Mostly the answer is 304, no file
                .setCacheControl(CacheControl.noCache());
    }

    @Override
    public void addViewControllers(ViewControllerRegistry registry) {
        for (String page : PAGES) {
            registry.addViewController(page).setViewName("forward:" + page + "index.html");
        }
        // Without the slash at the end, the browser would look for the page's own files one folder too high
        registry.addRedirectViewController("/shop", "/shop/");
        registry.addRedirectViewController("/opspilot", "/opspilot/");
    }
}

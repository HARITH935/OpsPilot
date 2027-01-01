# The shop on this machine, in Docker Compose: `make` lists the commands. They are short forms; what they run is printed.
# The bad release can only be switched here. The website has no button for it and the services no address (ADR 0048).

COMPOSE := docker compose -f deploy/docker/docker-compose.yml --profile apps
ENV := deploy/docker/.env

.PHONY: help up down seed reset bad-release rollback fault-status test test-services test-e2e

help:            ## this list
	@awk -F ':.*## ' '/^[a-z0-9-]+:.*## / { printf "  make %-14s %s\n", $$1, $$2 }' Makefile

up: $(ENV)       ## build and start the shop, and wait until it is healthy: http://localhost:8080
	$(COMPOSE) up --detach --build --wait

down:            ## stop it; the orders and the stock are kept
	$(COMPOSE) down

seed: $(ENV)     ## create the tables and the ten products (each service does it when it starts; safe to repeat)
	$(COMPOSE) up --detach --wait order-service inventory-service payment-service

reset: $(ENV)    ## start over: DELETES every order, payment and event; the stock is back to the first day's
	$(COMPOSE) down --volumes
	$(COMPOSE) up --detach --wait

# Both releases are the same image; only RELEASE differs. --no-deps: nothing but order-service is touched
bad-release:     ## release v2-bad of order-service: about 3 in 10 order requests fail
	RELEASE=v2-bad $(COMPOSE) up --detach --no-deps --no-build --wait order-service

rollback:        ## back to release v1
	RELEASE=v1 $(COMPOSE) up --detach --no-deps --no-build --wait order-service

fault-status:    ## which release runs, and how many order requests failed since it started
	@deploy/docker/fault-status.sh

test: test-services test-e2e   ## every test of the shop (needs Java 21, uv and Docker; the shop must be down)

test-services:   ## the Java services: unit tests, and tests with a real Postgres, Kafka and Redis
	cd services && ./mvnw --batch-mode --no-transfer-progress verify

test-e2e: $(ENV) ## the whole shop through its front door
	cd e2e && uv sync --locked && uv run pytest

# The passwords: random, made once, never in Git. Only if the file is missing (the same command as in README.md)
.DELETE_ON_ERROR:   # a file left half written by a failed command is not "made"
$(ENV):
	awk '/=change-me$$/{c="openssl rand -hex 16"; c|getline p; close(c); sub(/change-me$$/,p)}1' $(ENV).example > $(ENV)

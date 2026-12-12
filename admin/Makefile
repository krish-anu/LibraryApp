.DEFAULT_GOAL := help

PORT ?= 3000
BUILD_ARGS ?=
PLAYWRIGHT_ARGS ?=
PLAYWRIGHT := ./node_modules/.bin/playwright

.PHONY: help install install-browsers dev build start lint typecheck audit validate-static validate test test-unauth test-auth-state test-authenticated

help:
	@printf '%s\n' 'make install            Install npm dependencies' \
		'make install-browsers   Install Playwright browsers' \
		'make dev                Start Next.js (PORT=3000)' \
		'make build / start      Build or serve the production app' \
		'make validate           Run lint, type checks, build, and smoke tests' \
		'make test               Run the full Playwright suite' \
		'make test-auth-state    Test saving and restoring browser auth state' \
		'make audit              Check npm dependencies for high-severity issues'

install:
	npm ci

install-browsers:
	$(PLAYWRIGHT) install

dev:
	npm run dev -- --port "$(PORT)"

build:
	npm run build -- $(BUILD_ARGS)

start:
	npm run start -- --port "$(PORT)"

lint:
	npm run lint

typecheck:
	./node_modules/.bin/next typegen
	./node_modules/.bin/tsc --noEmit

audit:
	npm audit --audit-level=high

validate-static: lint typecheck
	$(MAKE) build

validate: validate-static
	$(MAKE) test-unauth

test:
	$(PLAYWRIGHT) test $(PLAYWRIGHT_ARGS)

test-unauth:
	$(PLAYWRIGHT) test tests/e2e/admin-auth-and-smoke.spec.ts --grep unauthenticated $(PLAYWRIGHT_ARGS)

test-auth-state:
	$(PLAYWRIGHT) test tests/e2e/auth/save-admin-auth-state.spec.ts --project=chromium

test-authenticated: test

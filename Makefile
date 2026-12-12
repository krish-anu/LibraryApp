.DEFAULT_GOAL := validate

SERVER_TEST_DATABASE_URL ?= postgresql+psycopg2://postgres:postgres@localhost:15432/libraryapp_test

.PHONY: validate validate-client test test-server test-server-local test-server-all test-server-live-auth test-server-complete test-client test-admin test-admin-static test-admin-unauth test-admin-auth-state test-admin-authenticated dev-server dev-client dev-admin

validate: test-server-local validate-client test-admin-static
	$(MAKE) test-admin-unauth

test: test-server test-client test-admin

dev-server:
	$(MAKE) -C server dev

dev-client:
	$(MAKE) -C client dev

dev-admin:
	$(MAKE) -C admin dev

test-server:
	$(MAKE) -C server test-critical TEST_DATABASE_URL="$(SERVER_TEST_DATABASE_URL)"

test-server-local:
	$(MAKE) -C server test TEST_DATABASE_URL="$(SERVER_TEST_DATABASE_URL)"

test-server-live-auth:
	$(MAKE) -C server test-live-auth TEST_DATABASE_URL="$(SERVER_TEST_DATABASE_URL)"

test-server-all:
	$(MAKE) -C server test-all TEST_DATABASE_URL="$(SERVER_TEST_DATABASE_URL)"

test-server-complete: test-server-all

test-client:
	$(MAKE) -C client test

validate-client:
	$(MAKE) -C client validate

test-admin-static:
	$(MAKE) -C admin validate-static

test-admin:
	$(MAKE) -C admin test

test-admin-unauth:
	$(MAKE) -C admin test-unauth

test-admin-auth-state:
	$(MAKE) -C admin test-auth-state

test-admin-authenticated:
	$(MAKE) -C admin test-authenticated

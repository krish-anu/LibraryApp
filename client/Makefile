.DEFAULT_GOAL := help

DEVICE ?=
# Local, git-ignored dart-define file (KEY=value per line).
# Create it with: cp .env.local.example .env.local
ENV_FILE ?= .env.local
DEFAULT_SERVER_URL := http://10.0.2.2:8000

ENV_FILE_EXISTS := $(wildcard $(ENV_FILE))
# Returns "yes" when KEY has a non-empty value in ENV_FILE.
env_file_has = $(if $(ENV_FILE_EXISTS),$(if $(shell grep -s '^$(1)=..*' '$(ENV_FILE)'),yes))
# A key is configured when passed to make (or exported) or set in ENV_FILE.
configured = $(or $($(1)),$(call env_file_has,$(1)))

# Precedence: make/env variables > ENV_FILE > defaults.
# Flutter gives --dart-define priority over --dart-define-from-file.
DART_DEFINES = $(if $(ENV_FILE_EXISTS),--dart-define-from-file="$(ENV_FILE)") \
	$(if $(SERVER_URL),--dart-define="SERVER_URL=$(SERVER_URL)",$(if $(call env_file_has,SERVER_URL),,--dart-define="SERVER_URL=$(DEFAULT_SERVER_URL)")) \
	$(if $(ASGARDEO_CLIENT_ID),--dart-define="ASGARDEO_CLIENT_ID=$(ASGARDEO_CLIENT_ID)") \
	$(if $(ASGARDEO_BASE_URL),--dart-define="ASGARDEO_BASE_URL=$(ASGARDEO_BASE_URL)") \
	$(if $(ASGARDEO_REDIRECT_URL),--dart-define="ASGARDEO_REDIRECT_URL=$(ASGARDEO_REDIRECT_URL)") \
	$(if $(ASGARDEO_SELF_SERVICE_PORTAL_URL),--dart-define="ASGARDEO_SELF_SERVICE_PORTAL_URL=$(ASGARDEO_SELF_SERVICE_PORTAL_URL)") \
	$(if $(APP_VERSION),--dart-define="APP_VERSION=$(APP_VERSION)")

REQUIRED_KEYS := ASGARDEO_CLIENT_ID ASGARDEO_BASE_URL
MISSING_KEYS = $(strip $(foreach key,$(REQUIRED_KEYS),$(if $(call configured,$(key)),,$(key))))

.PHONY: help install devices check-config adb-reverse dev build format-check analyze test coverage validate

help:
	@printf '%s\n' 'make install        Install Flutter dependencies' \
		'make devices        List available Flutter devices' \
		'make dev            Run Flutter using .env.local (optional DEVICE, SERVER_URL)' \
		'make build          Build a debug Android APK using .env.local' \
		'make check-config   Check required Asgardeo settings (values are not printed)' \
		'make adb-reverse    Forward phone localhost:8000 to this machine (USB device)' \
		'make test           Run Flutter tests' \
		'make coverage       Run tests with coverage' \
		'make validate       Check formatting, analyze, and run tests'

install:
	flutter pub get

devices:
	flutter devices

# Fails fast, before a slow build, when required settings are missing.
check-config:
	@if [ -n "$(MISSING_KEYS)" ]; then \
		echo "Missing required settings: $(MISSING_KEYS)"; \
		echo "Add them to client/$(ENV_FILE) (template: .env.local.example) or pass KEY=value to make."; \
		exit 1; \
	fi
	@echo "Config OK ($(if $(ENV_FILE_EXISTS),using $(ENV_FILE),no env file; using make variables))"

# Physical device over USB: forward the device's localhost:8000 to this
# machine (use SERVER_URL=http://127.0.0.1:8000). Lost on unplug/adb restart.
adb-reverse:
	adb $(if $(DEVICE),-s "$(DEVICE)") reverse tcp:8000 tcp:8000

dev: check-config
	flutter run $(if $(DEVICE),-d "$(DEVICE)") $(DART_DEFINES)

build: check-config
	flutter build apk --debug $(DART_DEFINES)

format-check:
	dart format --output=none --set-exit-if-changed lib test

analyze:
	flutter analyze

test:
	flutter test

coverage:
	flutter test --coverage

validate: format-check analyze test

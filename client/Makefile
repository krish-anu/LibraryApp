.DEFAULT_GOAL := help

DEVICE ?=
SERVER_URL ?= http://10.0.2.2:8000

DART_DEFINES = --dart-define="SERVER_URL=$(SERVER_URL)" \
	$(if $(ASGARDEO_CLIENT_ID),--dart-define="ASGARDEO_CLIENT_ID=$(ASGARDEO_CLIENT_ID)") \
	$(if $(ASGARDEO_BASE_URL),--dart-define="ASGARDEO_BASE_URL=$(ASGARDEO_BASE_URL)") \
	$(if $(ASGARDEO_REDIRECT_URL),--dart-define="ASGARDEO_REDIRECT_URL=$(ASGARDEO_REDIRECT_URL)") \
	$(if $(ASGARDEO_SELF_SERVICE_PORTAL_URL),--dart-define="ASGARDEO_SELF_SERVICE_PORTAL_URL=$(ASGARDEO_SELF_SERVICE_PORTAL_URL)")

.PHONY: help install devices dev build format-check analyze test coverage validate

help:
	@printf '%s\n' 'make install        Install Flutter dependencies' \
		'make devices        List available Flutter devices' \
		'make dev            Run Flutter (optional DEVICE and SERVER_URL)' \
		'make build          Build a debug Android APK' \
		'make test           Run Flutter tests' \
		'make coverage       Run tests with coverage' \
		'make validate       Check formatting, analyze, and run tests'

install:
	flutter pub get

devices:
	flutter devices

dev:
	flutter run $(if $(DEVICE),-d "$(DEVICE)") $(DART_DEFINES)

build:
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

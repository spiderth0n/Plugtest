.PHONY: help install test lint fmt run demo android-demo mcp clean

PY ?= python3
VENV := .venv
BIN := $(VENV)/bin
DEMO_OUT ?= /tmp/plugtest-echo

help:
	@echo "make install       - create .venv and install Plugtest with dev extras"
	@echo "make test          - run the offline pytest suite"
	@echo "make lint          - ruff check + format check"
	@echo "make run           - plugtest doctor (toolchain report)"
	@echo "make demo          - analyze + build + static verify examples/echo-mcp"
	@echo "make android-demo  - demo plus ./gradlew assembleDebug (JDK 17 + Android SDK)"
	@echo "make mcp           - MCP handshake against plugtest mcp"

install:
	$(PY) -m venv $(VENV)
	$(BIN)/pip install -e ".[dev]"

test:
	$(BIN)/pytest -q

lint:
	$(BIN)/ruff check .
	$(BIN)/ruff format --check .

fmt:
	$(BIN)/ruff format .

run:
	$(BIN)/plugtest doctor

demo:
	$(BIN)/plugtest analyze examples/echo-mcp --report-dir plugtest-reports
	$(BIN)/plugtest build examples/echo-mcp --out $(DEMO_OUT) --force
	$(BIN)/plugtest verify $(DEMO_OUT) --no-gradle

android-demo:
	$(BIN)/plugtest build examples/echo-mcp --out $(DEMO_OUT) --force
	$(BIN)/plugtest verify $(DEMO_OUT) --no-device

mcp:
	@printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}' '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' | $(BIN)/plugtest mcp | $(BIN)/python -c "import sys; [print(l[:120]) for l in sys.stdin]"

clean:
	rm -rf plugtest-reports $(DEMO_OUT) .pytest_cache .ruff_cache

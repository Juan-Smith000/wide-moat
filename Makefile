# wide-moat — common commands
#   make test    offline tests (no network, no yfinance calls)
#   make scan    full scan (needs network access to yfinance)
#   make quick   fast scan on 5 tickers, for a smoke test
#   make help    CLI help

PY ?= python3
VENV ?= .venv
TICKERS ?= AAPL,MSFT,V,MA,NOW

.PHONY: help venv install test compile scan quick clean

help:
	@$(PY) main.py --help

venv:
	$(PY) -m venv $(VENV)
	$(VENV)/bin/pip install -U pip

install: venv
	$(VENV)/bin/pip install -r requirements.txt

test:
	$(PY) -m unittest discover -s tests -v

compile:
	$(PY) -m compileall -q main.py scanner.py reporter.py scheduler.py

scan:
	$(PY) main.py

quick:
	$(PY) main.py --tickers $(TICKERS)

clean:
	find . -name __pycache__ -type d -exec rm -rf {} + 2>/dev/null || true
	rm -rf results/ .venv/

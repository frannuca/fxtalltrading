# fxalltrading

Minimal FXAll QuickFIX demo and unit tests.

Usage
- Demo is QuickFIX-based. To run the demo you need a QuickFIX config and a reachable FIX acceptor.
- Avoid accidental network runs: the demo only runs when FXALL_DEMO=1.

Quick start
1) Create or customize a QuickFIX config file. A sample is provided at quickfix.cfg.sample.
2) Install runtime QuickFIX if you plan to run against a real counterparty: the python package is typically named `quickfix`.
3) Run demo (example):
   FXALL_DEMO=1 FXALL_FIX_CFG=/path/to/quickfix.cfg python main.py

Unit tests
- Unit tests mock the QuickFIX API so they run without the real library or a live FIX session.
- Install test deps and run:
  pip install -e .[testing]
  pytest

Files of interest
- fxall/client.py  -- QuickFIX-based client and FXFixApp
- main.py         -- demo that starts initiator, sends QuoteRequest and NewOrderSingle, and waits for responses
- tests/test_client.py -- unit tests that inject a fake quickfix module
- quickfix.cfg.sample -- sample QuickFIX config file

CI
- A GitHub Actions workflow is included (.github/workflows/ci.yml) that runs pytest using the mocked quickfix implementation.

Notes
- The QuickFIX client is intentionally minimal. Customize message fields, groups, and handlers to match your counterparty's FIX dictionary and workflow.

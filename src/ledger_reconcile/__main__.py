"""Module execution entrypoint for `python -m ledger_reconcile`."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())

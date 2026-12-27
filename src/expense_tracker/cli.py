"""`expense-tracker`: serve the app on this machine only."""

import argparse
import os
from pathlib import Path

import uvicorn

from .app import app_from_env


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the expense tracker on localhost.")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--db", type=Path, help="database file (default: ~/.expense-tracker/)")
    args = parser.parse_args()
    if args.db:
        os.environ["EXPENSE_TRACKER_DB"] = str(args.db)
    # Loopback only: there is no login, so the app must never be exposed to a network.
    uvicorn.run(app_from_env(), host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()

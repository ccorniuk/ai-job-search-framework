"""Entry point for `python -m job_search_framework`."""

from __future__ import annotations

import sys

from job_search_framework.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

#!/usr/bin/env python3
"""Backward-compatible entry point for :mod:`geocord`."""

from geocord import *  # noqa: F401,F403
from geocord import main


if __name__ == "__main__":
    raise SystemExit(main())

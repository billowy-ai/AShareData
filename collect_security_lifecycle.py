#!/usr/bin/env python3
"""Backward-compatible entry point for the metadata-backed lifecycle pipeline."""
from scripts.collect_security_lifecycle import main

if __name__ == "__main__":
    raise SystemExit(main())

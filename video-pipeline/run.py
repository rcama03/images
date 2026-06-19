#!/usr/bin/env python3
"""Thin entrypoint: `python run.py --script ... --voiceover ... --out ...`"""

from vidgen.cli import main

if __name__ == "__main__":
    raise SystemExit(main())

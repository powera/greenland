#!/usr/bin/env python3
"""Varle entry point.

"Varlė" means "frog" in Lithuanian: it changes forms.  Finds each lemma
sense's derivational family (speculation -> speculate, quick -> quickly),
links existing senses and stages missing relatives as pending imports.
"""

import sys
from pathlib import Path

if str(Path(__file__).parent.parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent.parent))

from agents.varle.cli import main

if __name__ == "__main__":
    sys.exit(main())

"""python -m skills.openclaw: generate the OpenClaw catalog (skills/openclaw/docs/openclaw.md)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from skills.openclaw.generate import DEFAULT_CONFIG, DEFAULT_OUT, GenerateError, generate

parser = argparse.ArgumentParser(prog="python -m skills.openclaw", description=__doc__)
parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="config file (default: %(default)s)")
parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output folder (default: %(default)s)")
args = parser.parse_args()
try:
    print(generate(args.config, args.out))
except GenerateError as e:
    sys.exit(f"error: {e}")

"""go2-skill <skill> '<JSON params>': run a skill of the OpenClaw catalog this file sits in, as ``python -m`` would
(skills/openclaw/docs/openclaw.md). The generator copies it to <out>/go2-skill with a shebang and SKILLS filled in."""

import runpy
import sys
from pathlib import Path

SKILLS: tuple[str, ...] = ()  # the catalog's skills, written in by the generator

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in SKILLS:
        sys.exit(f"usage: go2-skill <skill> '<JSON params>'; skills: {', '.join(SKILLS)}")
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # the catalog, ahead of this repository's installed skills
    runpy.run_module(f"skills.{sys.argv.pop(1)}", run_name="__main__", alter_sys=True)

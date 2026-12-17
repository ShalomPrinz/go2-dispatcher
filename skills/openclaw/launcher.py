"""go2-skill <skill> '<JSON params>': run a skill of the OpenClaw catalog this file sits in, as ``python -m`` would
(skills/openclaw/docs/openclaw.md). The generator copies it to <out>/go2-skill under a shebang naming its python."""

from __future__ import annotations

import runpy
import sys
from pathlib import Path


def main() -> None:
    catalog = Path(__file__).resolve().parent  # through the PATH symlink to <out>
    skills = sorted(p.parent.name for p in catalog.glob("skills/*/SKILL.md"))
    if len(sys.argv) < 2 or sys.argv[1] not in skills:
        print(f"usage: go2-skill <skill> '<JSON params>'; skills: {', '.join(skills)}", file=sys.stderr)
        sys.exit(2)
    sys.path.insert(0, str(catalog))  # ahead of this repository's own installed skills package
    runpy.run_module(f"skills.{sys.argv.pop(1)}", run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    main()

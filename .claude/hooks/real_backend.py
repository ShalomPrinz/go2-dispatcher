"""PreToolUse hook: deny an edit that sets the real robot backend in TOML or GO2_BACKEND (.claude/hooks/README.md)."""

from __future__ import annotations

import json
import re
import sys

import hooklib

TOML_REAL = re.compile(r"""\bbackend\s*=\s*["']real["']""", re.IGNORECASE)
ENV_REAL = re.compile(r"""\bGO2_BACKEND\s*=\s*["']?real\b""", re.IGNORECASE)


def main() -> None:
    path = hooklib.written_path()
    tool_input = hooklib.payload().get("tool_input")
    if path is None or not isinstance(tool_input, dict):
        return
    text = tool_input.get("new_string") or tool_input.get("content") or tool_input.get("new_source")
    if not isinstance(text, str) or path.suffix == ".md":
        return
    if not (ENV_REAL.search(text) or (path.suffix == ".toml" and TOML_REAL.search(text))):
        return
    reason = (
        f"Setting the real robot backend in {path.name} is blocked: agents never use the real backend "
        "(docs/safety.md). Use the stub; a person sets `real` by hand at the robot with the e-stop in reach."
    )
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                }
            }
        )
    )


if __name__ == "__main__":
    main()
    sys.exit(0)

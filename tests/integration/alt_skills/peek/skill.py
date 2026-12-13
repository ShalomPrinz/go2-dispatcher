"""Test skill: detect_object under another name; a vision service client."""

from skills.detect_object.skill import body
from skills.runtime import detect  # the vision call the registry checks against uses_vision

__all__ = ["body", "detect"]

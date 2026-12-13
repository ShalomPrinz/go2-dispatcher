"""Valid test skill package whose vision call sits in a submodule, as in skills/<name>/: POLICY.name == "demo"."""

from dispatcher.tests.helpers.skill_modules.vision_pkg import skill

__all__ = ["skill"]

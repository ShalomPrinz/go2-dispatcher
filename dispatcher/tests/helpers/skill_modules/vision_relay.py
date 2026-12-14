"""A runtime-like helper outside the vision_via test skill: calls vision_pkg's vision call, holds no client."""

from dispatcher.tests.helpers.skill_modules.vision_pkg.skill import look


def relay() -> object:
    return look()

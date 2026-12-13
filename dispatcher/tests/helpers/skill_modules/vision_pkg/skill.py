"""The code of the vision_pkg test skill: defines a vision call."""

from services.vision import client


def look() -> object:
    return client

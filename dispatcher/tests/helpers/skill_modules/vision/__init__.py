"""Valid test skill package with a vision call: POLICY.name == "demo"."""

from services.vision import client


def look() -> object:  # a vision call: the registry checks the defining module's globals, not names
    return client

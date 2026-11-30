"""The plan the model submits (dispatcher/docs/loop-and-context.md)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import StrictInt, StrictStr, model_validator

from ..models import Model

# the single source of the statuses; the submit_plan enum is derived from it (dispatcher/docs/loop-and-context.md)
PlanStatus = Literal["PLAN", "DONE", "ABORT", "ASK"]

MAX_WATCH_CLASSES = 5  # classes in one watch request; stop_on first, the rest dropped (tunable)
WATCH_SKILLS = frozenset({"turn", "walk"})  # steps followed by the watch (dispatcher/docs/loop-and-context.md)


class PlanStep(Model):
    skill: StrictStr
    params: dict[str, Any] = {}


class Plan(Model):
    status: PlanStatus
    steps: list[PlanStep] = []
    replan_after: StrictInt | None = None  # 1-based step index within this plan
    message: StrictStr | None = None
    watch: list[StrictStr] = []  # COCO classes to look for after each ok turn and walk step
    stop_on: list[StrictStr] = []  # COCO classes that end the plan when seen; watched too

    @model_validator(mode="before")
    @classmethod
    def _normalise_status(cls, data: Any) -> Any:
        # the API does not guarantee enum casing in non-strict mode
        if isinstance(data, dict) and isinstance(data.get("status"), str):
            data = {**data, "status": data["status"].strip().upper()}
        if isinstance(data, dict):  # COCO names are lowercase, as detect_object reads its target
            for key in ("watch", "stop_on"):
                if isinstance(data.get(key), list):
                    data = {**data, key: [c.strip().lower() if isinstance(c, str) else c for c in data[key]]}
        return data

    def _watch_union(self) -> list[str]:
        return list(dict.fromkeys([*self.stop_on, *self.watch]))

    @property
    def watch_targets(self) -> tuple[str, ...]:
        """The classes one watch looks for: ``stop_on`` then ``watch``, without duplicates, the first
        ``MAX_WATCH_CLASSES`` (dispatcher/docs/loop-and-context.md)."""
        return tuple(self._watch_union()[:MAX_WATCH_CLASSES])

    @property
    def watch_dropped(self) -> tuple[str, ...]:
        """The classes past ``MAX_WATCH_CLASSES``: neither watched nor stopping the plan."""
        return tuple(self._watch_union()[MAX_WATCH_CLASSES:])

    @property
    def stop_targets(self) -> frozenset[str]:
        """The ``stop_on`` classes that are watched."""
        return frozenset(self.stop_on).intersection(self.watch_targets)

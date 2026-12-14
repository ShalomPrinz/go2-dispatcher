"""The plan the model submits (dispatcher/docs/loop-and-context.md)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import StrictInt, StrictStr, model_validator

from ..models import Model, Sighting, StopOn, lower_class

# the single source of the statuses; the submit_plan enum is derived from it (dispatcher/docs/loop-and-context.md)
PlanStatus = Literal["PLAN", "DONE", "ABORT", "ASK"]

MAX_WATCH_CLASSES = 5  # classes in one watch request; the step's stop_on first, the rest dropped (tunable)
WATCH_SKILLS = frozenset({"turn", "walk"})  # steps followed by the watch (dispatcher/docs/loop-and-context.md)
WAKE_SKILLS = frozenset({"wait"})  # steps that take wake_on (dispatcher/docs/loop-and-context.md)


class PlanStep(Model):
    skill: StrictStr
    params: dict[str, Any] = {}
    stop_on: list[StopOn] = []  # turn and walk only: classes that end the plan after this step
    wake_on: list[StopOn] = []  # wait only: classes that end the wait early; the plan goes on

    def stops(self) -> dict[str, StopOn]:
        """The distinct ``stop_on`` entries by class, the first of each kept."""
        return _distinct(self.stop_on)

    def wakes(self) -> list[StopOn]:
        """The distinct ``wake_on`` entries, the first of each class kept, cut to ``MAX_WATCH_CLASSES``."""
        return list(_distinct(self.wake_on).values())[:MAX_WATCH_CLASSES]

    def wakes_dropped(self) -> list[str]:
        """The distinct ``wake_on`` classes past ``MAX_WATCH_CLASSES``: never checked."""
        return list(_distinct(self.wake_on))[MAX_WATCH_CLASSES:]


def _distinct(entries: Sequence[StopOn]) -> dict[str, StopOn]:
    out: dict[str, StopOn] = {}
    for entry in entries:
        out.setdefault(entry.name, entry)
    return out


class Plan(Model):
    status: PlanStatus
    steps: list[PlanStep] = []
    replan_after: StrictInt | None = None  # 1-based step index within this plan
    message: StrictStr | None = None
    watch: list[StrictStr] = []  # COCO classes to look for after each ok turn and walk step

    @model_validator(mode="before")
    @classmethod
    def _normalise_status(cls, data: Any) -> Any:
        # the API does not guarantee enum casing in non-strict mode
        if isinstance(data, dict) and isinstance(data.get("status"), str):
            data = {**data, "status": data["status"].strip().upper()}
        if isinstance(data, dict) and isinstance(data.get("watch"), list):
            data = {**data, "watch": [lower_class(c) for c in data["watch"]]}
        return data

    def watch_set(self, step: int) -> WatchSet:
        """The watch after plan step ``step`` (1-based): its ``stop_on`` classes, then ``watch``, without
        duplicates, cut to ``MAX_WATCH_CLASSES``; empty after a step outside ``WATCH_SKILLS``
        (dispatcher/docs/loop-and-context.md)."""
        s = self.steps[step - 1]
        if s.skill not in WATCH_SKILLS:
            return WatchSet()
        stops = s.stops()
        union = list(dict.fromkeys([*stops, *self.watch]))
        targets = tuple(union[:MAX_WATCH_CLASSES])
        return WatchSet(
            targets=targets,
            stops=tuple(e for c, e in stops.items() if c in targets),
            dropped=tuple(union[MAX_WATCH_CLASSES:]),
        )

    def watch_dropped(self) -> list[dict[str, Any]]:
        """Per watched or woken step, the classes cut off past ``MAX_WATCH_CLASSES``, for the run log."""
        out: list[dict[str, Any]] = []
        for i in range(1, len(self.steps) + 1):
            dropped = self.watch_set(i).dropped or self.steps[i - 1].wakes_dropped()
            if dropped:
                out.append({"step": i, "classes": list(dropped)})
        return out


@dataclass(frozen=True)
class WatchSet:
    targets: tuple[str, ...] = ()  # the classes the watch looks for
    stops: tuple[StopOn, ...] = ()  # the step's stop_on entries whose class is watched
    dropped: tuple[str, ...] = ()  # classes past MAX_WATCH_CLASSES: neither watched nor stopping the plan


def stop_hits(stops: Sequence[StopOn], seen: Mapping[str, Sighting | None]) -> list[tuple[StopOn, Sighting]]:
    """The entries met: seen, and with ``within_m`` at a known ``distance_m <= within_m``."""
    hits: list[tuple[StopOn, Sighting]] = []
    for e in stops:
        s = seen.get(e.name)
        if s is None:
            continue
        if e.within_m is None or (s.distance_m is not None and s.distance_m <= e.within_m):
            hits.append((e, s))
    return hits

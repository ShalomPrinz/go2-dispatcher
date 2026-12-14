"""The types a catalog skill module uses, with the response fields of contract/docs/contract.md. Standard library
only."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Literal, NamedTuple


class ErrorCode(str, Enum):
    """The error codes the direct runtime reports, each one of contract.schema.ErrorCode's values."""

    SDK_ERROR = "sdk_error"
    EXCEPTION = "exception"
    UNSUPPORTED_OBJECT = "unsupported_object"
    DETECTOR_ERROR = "detector_error"
    CAMERA_UNAVAILABLE = "camera_unavailable"
    BAD_FRAME = "bad_frame"
    WEIGHTS_MISSING = "weights_missing"
    MOTION_REJECTED = "motion_rejected"

    def __str__(self) -> str:  # Python 3.10 has no StrEnum
        return self.value


@dataclass(frozen=True)
class SkillOutcome:
    """What a skill body returns; build it with ok() or error()."""

    status: Literal["ok", "error"]
    observations: dict
    error_code: ErrorCode | None
    error_message: str | None
    timing: dict

    @classmethod
    def ok(cls, *, observations: dict, timing: dict) -> SkillOutcome:
        return cls("ok", observations, None, None, timing)

    @classmethod
    def error(cls, code: ErrorCode, message: str, *, observations: dict, timing: dict) -> SkillOutcome:
        return cls("error", observations, code, message, timing)


class Velocity(NamedTuple):
    """Body-frame velocity for Move: m/s forward and left, rad/s counter-clockwise."""

    vx: float
    vy: float
    vyaw: float


@dataclass(frozen=True)
class DetectResult:
    """One detection, as the copied boxes.py builds it."""

    found: bool
    angle_deg: float | None = None
    distance_m: float | None = None
    confidence: float | None = None


@dataclass(frozen=True)
class Detection:
    """One detect result and its timing."""

    found: bool
    angle_deg: float | None
    distance_m: float | None
    confidence: float | None
    timing: dict


class VisionError(Exception):
    """The detection failed: the skill error code, its message and the timing so far."""

    def __init__(self, code: ErrorCode, message: str, timing: dict) -> None:
        super().__init__(message)
        self.code, self.message, self.timing = code, message, timing


def describe_exception(e: BaseException) -> str:
    """ "<ExceptionType>: <first line of str(e)>", as contract.schema.describe_exception."""
    first = str(e).splitlines()[0] if str(e) else ""
    return f"{type(e).__name__}: {first}"

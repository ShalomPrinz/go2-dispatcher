"""The vision service protocol (services/vision/docs/vision.md): one JSON request and one JSON reply per
connection, encoded as contract/wire.py does, the detector's errors and result, and the service's lifecycle
constants. Standard library and contract only; imported by the service, by its client
(services/vision/client.py), by detect_object and by the dispatcher."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass

from contract.backend import BackendNotConfigured
from contract.schema import ErrorCode, describe_exception

SERVICE_MODULE = "services.vision.service"  # the ``python -m`` target; the dispatcher starts it without importing it
READY_LINE = "ready"
STARTUP_TIMEOUT_S = 30.0  # torch import + YOLO load + first predict + DDS init on the lab machine (tunable)
STOP_GRACE_S = 2.0  # SIGTERM to SIGKILL (tunable)

MAX_MESSAGE_BYTES = 16384  # a reply for all 80 COCO classes is about 7 kB


class DetectorError(Exception):
    """Base for detector failures; ``code`` is the skill error code (contract/docs/contract.md)."""

    code = ErrorCode.DETECTOR_ERROR


class CameraUnavailable(DetectorError):
    code = ErrorCode.CAMERA_UNAVAILABLE


class BadFrame(DetectorError):
    code = ErrorCode.BAD_FRAME


class WeightsMissing(DetectorError):
    code = ErrorCode.WEIGHTS_MISSING


class VisionUnavailable(DetectorError):
    """The vision service could not be reached or did not answer (services/vision/docs/vision.md)."""

    code = ErrorCode.VISION_UNAVAILABLE


@dataclass
class DetectResult:
    found: bool
    angle_deg: float | None = None  # degrees from the camera axis to the box centre, positive left, 0 in the dead zone
    distance_m: float | None = None  # metres along the floor from the lens; null at or above the horizon
    confidence: float | None = None


class ServiceError(DetectorError):
    """An error the service replied with; str() is its message, already ``<ExceptionType>: <message>``."""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code


def error_message(e: DetectorError) -> str:
    """The skill's error message for a detector failure: ``<ExceptionType>: <message>``."""
    return str(e) if isinstance(e, ServiceError) else f"{type(e).__name__}: {e}"


# --- service side ---------------------------------------------------------------


def ok_reply(results: dict[str, DetectResult]) -> dict:
    return {"results": {target: asdict(result) for target, result in results.items()}}


def error_reply(e: BaseException) -> dict:
    if isinstance(e, DetectorError):
        code = e.code
    elif isinstance(e, BackendNotConfigured):
        code = ErrorCode.BACKEND_NOT_CONFIGURED
    else:
        code = ErrorCode.DETECTOR_ERROR
    return {"error": {"code": str(code), "message": describe_exception(e)}}


# --- client side ----------------------------------------------------------------


def _is_real(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _parse_result(fields: dict) -> DetectResult:
    if "position" in fields or "bearing_deg" in fields:
        raise ValueError("reply has position or bearing_deg, not angle_deg: the vision service is out of date")
    result = DetectResult(**fields)
    if result.found and not (_is_real(result.angle_deg) and _is_real(result.confidence)):
        raise ValueError("a found result needs angle_deg and confidence")
    if result.distance_m is not None and not isinstance(result.distance_m, (int, float)):
        raise ValueError("distance_m must be a number or null")
    return result


def parse_reply(reply: dict, targets: Sequence[str]) -> dict[str, DetectResult]:
    """One result per target, or ServiceError for an error reply; VisionUnavailable if the reply is malformed."""
    try:
        if "error" in reply:
            error = reply["error"]
            raise ServiceError(ErrorCode(error["code"]), str(error["message"]))
        if "results" not in reply:
            raise ValueError("reply has no results: the vision service is out of date")
        results = {target: _parse_result(fields) for target, fields in reply["results"].items()}
        if results.keys() != set(targets):
            raise ValueError("reply results do not match the requested targets")
        return results
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        raise VisionUnavailable(f"malformed reply: {e}") from None

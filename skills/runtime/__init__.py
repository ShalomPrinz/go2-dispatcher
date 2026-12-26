"""Skill runtime (skills/docs/skills.md). The package is the interface a skill module imports: the result type,
error codes, shared constants and the motion, vision and wait calls. run_skill, the motion and vision helpers and the
stub's skill faults are its submodules."""

from contract.constants import YAW_SIGN
from contract.runtime import SkillOutcome
from contract.schema import ErrorCode
from contract.vision import COCO_CLASSES
from services.sdk.constants import LINEAR_RAMP_S, YAW_RAMP_S
from services.sdk.target import CappedMove
from skills.runtime.motion import Velocity, actions, move_toward, single_action
from skills.runtime.vision import Detection, VisionError, detect
from skills.runtime.wake import wait

__all__ = [
    "COCO_CLASSES",
    "LINEAR_RAMP_S",
    "YAW_RAMP_S",
    "YAW_SIGN",
    "CappedMove",
    "Detection",
    "ErrorCode",
    "SkillOutcome",
    "Velocity",
    "VisionError",
    "actions",
    "detect",
    "move_toward",
    "single_action",
    "wait",
]

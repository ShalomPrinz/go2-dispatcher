"""Skill: look through the front camera once for a COCO object (skills/docs/skills.md). Never moves."""

from __future__ import annotations

import difflib

from skills.runtime import COCO_CLASSES, ErrorCode, SkillOutcome, VisionError, detect

SUGGESTIONS_N = 3
SUGGESTIONS_CUTOFF = 0.5
CONFIDENCE_DECIMALS = 2
REPLY_WAIT_S = 5.0  # vision service reply: camera grab with its retry (under about 2 s) + inference (tunable)


def unsupported_message(target: str) -> str:
    close = difflib.get_close_matches(target, COCO_CLASSES, n=SUGGESTIONS_N, cutoff=SUGGESTIONS_CUTOFF)
    if close:
        return f"'{target}' is not a detectable object. Closest supported: {', '.join(close)}."
    return f"'{target}' is not a detectable object."


def body(params: dict) -> SkillOutcome:
    target = params["target"].strip().lower()
    obs: dict = {"target": target}
    if target not in COCO_CLASSES:
        return SkillOutcome.error(
            ErrorCode.UNSUPPORTED_OBJECT, unsupported_message(target), observations=obs, timing={}
        )
    try:
        found = detect(target, REPLY_WAIT_S)
    except VisionError as e:
        return SkillOutcome.error(e.code, e.message, observations=obs, timing=e.timing)
    obs["object_found"] = found.found
    if found.found and found.confidence is not None:  # protocol.parse_reply checked the fields
        obs.update(
            angle_deg=found.angle_deg,
            distance_m=found.distance_m,
            confidence=round(float(found.confidence), CONFIDENCE_DECIMALS),
        )
    return SkillOutcome.ok(observations=obs, timing=found.timing)

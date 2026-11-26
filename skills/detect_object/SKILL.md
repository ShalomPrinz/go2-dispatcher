---
name: detect_object
entrypoint: skills.detect_object
description: Look through the front camera once and report whether an object is visible, where it is in the frame, and how far away it is. Does not move the robot.
params:
  target:
    type: string
    description: Object to look for, as a lowercase COCO class name (for example chair, person, bottle, cell phone).
expect:
  self_reported: true
uses_vision: true
---

## Use when
Checking whether an object is ahead, where it is and how far.

## Requires
None.

## Effect
Reports whether the target is visible and, if so, its position (left, center or right) and `distance_m`, metres along the floor from the camera to its base. 0.74 means 0.74 m or closer: you are at the object, do not walk toward it. Not seeing it is normal, not an error.

## Limits
Cannot see what is under, very close to or behind the camera. A target lost right after walking toward it was most likely reached or passed. To approach, walk at most `distance_m` minus 0.3 m, then look again. Targets are COCO class names; others fail with suggestions. `distance_m` reads too far for objects on a table or shelf, is null when the base is off the visible floor, and loses accuracy with range.

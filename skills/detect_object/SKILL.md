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
Locating an object ahead.

## Requires
None.

## Effect
If the target is seen, reports its `angle_deg` (degrees to `turn`: + left, - right; drop the sign; 0 = straight ahead, do not turn) and `distance_m`, metres along the floor from the camera to its base. 0.74 means 0.74 m or closer: you are at the object, do not walk toward it. Not seeing it is not an error.

## Limits
Blind under, very close to and behind the camera. A target lost just after walking toward it was likely reached or passed. Turn less for close objects off to the side. To approach, walk at most `distance_m` minus 0.3 m, then look again. Non-COCO targets fail with suggestions. `distance_m` reads too far for objects on a table or shelf, is null if the base is off the visible floor, and loses accuracy with range.

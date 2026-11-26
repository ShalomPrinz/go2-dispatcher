---
name: walk
entrypoint: skills.walk
description: Walk in a straight line forward, backward, or sideways by a distance, then stop.
params:
  direction:
    type: enum
    values: [forward, backward, left, right]
    description: Direction of travel relative to the robot's current heading.
  distance_m:
    type: number
    min: 0.1
    max: 3.0
    default: 0.9
    unit: metres
    description: Distance to travel.
expect:
  position_delta:
    param: distance_m
    tolerance_m: 0.15
requires:
  posture: [standing]
moves: true
---

## Use when
Moving the robot a set distance in a straight line without changing its heading.

## Requires
The robot is standing. Fails while sitting.

## Effect
Moves forward, backward, or sideways at 0.3 m/s until the measured position has changed by the given distance, then stops. Left and right are sideways steps; the heading does not change.

## Limits
walked_m reports the distance measured at the stop, which may differ from distance_m by a few centimetres, or be smaller if the walk hit its time limit. If the position cannot be measured, the walk runs for the time the distance should take: closed_loop is false and walked_m is null.

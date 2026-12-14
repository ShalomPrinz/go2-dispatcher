---
name: wait
entrypoint: skills.wait
description: Stay in place without moving for a number of seconds.
params:
  seconds:
    type: number
    min: 1
    max: 60
    default: 5
    unit: seconds
    description: How long to wait.
uses_vision: true
---

## Use when
The robot should pause where it is, for example to wait for someone or something.

## Requires
None. Works sitting or standing.

## Effect
Keeps the robot as it is, without moving, for the given time.

## Limits
waited_s reports how long it waited.

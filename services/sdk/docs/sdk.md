# Shared SDK package

The `services.sdk` package: every Unitree SDK and detector call that both systems of the study make, and the rule for when a walk or turn is over. This system's services import it, and the OpenClaw generator copies its modules unchanged into the catalog ([openclaw.md](../../../skills/openclaw/docs/openclaw.md#the-catalog)). What the calls do on the robot is in [robot.md](../../robot/docs/robot.md#sdk-and-dds-usage) and [vision.md](../../vision/docs/vision.md#object-detection).

## The package

| Module | Holds | Used here by |
|---|---|---|
| `services/sdk/channel.py` | `init(interface)`, `subscribe(topic, msg_type, on_message)` and `subscribe_state(on_message)`, with the DDS domain, the queue length and `SPORT_STATE_TOPIC` | `services.backend.dds`, the real robot backend |
| `services/sdk/clients.py` | `sport_client()`, `avoid_client()` and the avoidance guard `require_avoidance(avoid)`, with `AVOID_SWITCH_WAIT_S` | the real robot backend |
| `services/sdk/state.py` | `fields(msg)`: a `rt/sportmodestate` message as plain state fields; `derive_posture` and its two thresholds; `to_float` | the real robot backend |
| `services/sdk/move.py` | `MoveEnd`: [when a move is over](#when-a-move-is-over), with `Pose`, the yaw and position trackers, `YAW_STOP_MARGIN_RAD`, `DISTANCE_STOP_MARGIN_M` and `MAX_STATE_AGE_S` | the robot service's motion loop |
| `services/sdk/target.py` | `MoveTarget`: the yaw or distance a move stops at, its lead time, and the response's fields for the measured change; `CappedMove`: a skill's time cap and lead time | the robot protocol and client, the skills |
| `services/sdk/camera.py` | `video_client()`, `grab(video, on_failed)`, `decode(data)`, `GrabFailed`, with `CAMERA_TIMEOUT_S` and `GRAB_ATTEMPTS` | `RealDetector` |
| `services/sdk/yolo.py` | `load(weights)` and `detect(model, image, targets)`, with `IMGSZ` and `CONF` | `RealDetector` |
| `services/sdk/boxes.py` | `classify_box`, `floor_distance_m`, `bottom_row_px`, `angle_deg` and the camera model constants | `yolo.py`, the stub camera |
| `services/sdk/result.py` | `DetectResult` | the vision protocol, the detectors |
| `services/sdk/constants.py` | `CMD_PERIOD_S`, `SPORT_CLIENT_TIMEOUT_S`, `STATE_WAIT_S`, and the start ramp `LINEAR_RAMP_S`, `YAW_RAMP_S` | the robot service, its protocol and client, the sim, `walk` and `turn` |

Each module needs only the standard library and this package; SDK and detector imports are inside functions. `services.sdk` imports no other project package, not even `contract`, and reads no environment variable: the network interface and the weights path are arguments.

`constants.py`, `result.py` and `target.py` are the only modules a skill process of this system loads, through the client surfaces. The others stay off it, and only the robot package may import the clients and only the vision package the camera and YOLO calls, enforced by import contracts ([testing.md](../../../tests/docs/testing.md#import-boundaries)).

## When a move is over

`MoveEnd(vx, vy, vyaw, duration_s, target, read, on_open_loop)` holds the stop rule of one move and sends nothing itself. The caller builds it just before the first `Move`, sends `Move`, waits `CMD_PERIOD_S`, and asks `reached()`; when that returns true it sends `StopMove`. `read` returns the latest `Pose` (`position`, `imu_rpy`, `age_ms`) without waiting, `on_open_loop` gets a line of text for each fallback, `commanded_s` is the time commanded so far and `change` the measured change, `None` after a fallback. The rule itself (targets, margins, age limit, open-loop fallback, cap) is in [service.md](../../robot/docs/service.md#robot-service), under `move` with a `target`.

## What each side adds

The package has no per-process state and raises none of this system's errors, so each caller keeps its own:

| | This system | OpenClaw's direct runtime |
|---|---|---|
| DDS init | once per process under a lock, interface from `GO2_IFACE`, timed ([backend.md](../../backend/docs/backend.md#dds-init)) | once per process, interface written in by the generator |
| Refused guard | `StartupFailed`: the robot service exits | `motion_rejected`: the skill does not move |
| State reads | `StateStore`, `RobotState`, plus the obstacle distances from `rt/utlidar/range_info` | its own wait for a new message, plus `seq` |
| The `Move` loop | the robot service's, under the [lease](../../robot/docs/service.md#lease), stopped by its control connection, deadline and stop word | the skill process's own, `StopMove` on every exit, `SIGTERM` included |
| Camera and model | kept for the service's lifetime; `CameraUnavailable`, `BadFrame` | created on every call; `camera_unavailable`, `bad_frame` |

A caller initialises DDS before `clients`, `camera.video_client()` or a subscription.

## Design decisions

- **The SDK calls both systems make are one package that the catalog copies unchanged** (user decision). The avoidance guard, the client set-up, the state mapping, the camera grab and the best-box rule existed twice, so a fix after a robot run could reach one system and not the other, which would show up in the study as a difference between the systems. It is a package of its own, not part of `services.backend`, because the catalog holds no `contract` code and `services.backend` needs `contract`. Rejected: two copies kept in step by reading constants out of source files (it covered the values, not the code around them); the catalog importing this repository's package (the catalog must run without this system).
- **The rule for when a move is over is shared, the loop around it is not** (user decision: the skills must behave the same on both systems, while what this system adds around them stays its own). A walk timed on one system and measured on the other would compare the skills, not the systems. `MoveEnd` answers one question per command period and sends no command, so the service keeps its lease, abort check and stop path untouched and the catalog keeps its `try`/`finally`. Rejected: one shared loop with callbacks for the lease and the stop (the service's safety code would run inside a shared function); a second implementation in the catalog's runtime (the margins and the fallback could drift apart).
- **`MoveTarget` and `CappedMove` are apart from `MoveEnd`**, because the skills and the robot service's client surface need them and must not load the stop rule.
- **The package returns plain values and leaves errors, caching and logging to its callers.** `require_avoidance` returns the reason the robot must not move, `grab` reports each failed attempt to `on_failed`, and `decode` returns `None` for a bad frame. Each system turns those into its own error codes and log lines, so neither depends on the other's.
- **The state mapping reads every value it can** (user decision): numeric text, booleans, numpy and ctypes values all become numbers. Accepting them costs nothing, and a `null` would hide a value the robot sent. Rejected: `null` for a value of an unexpected type.
- **The subscription to `rt/utlidar/range_info` stays in the real robot backend.** The catalog reports no obstacle distances, so the topic is not a call both systems make.

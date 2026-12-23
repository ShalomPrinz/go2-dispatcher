# Shared SDK package

The `services.sdk` package: every Unitree SDK and detector call that both systems of the study make. This system's services import it, and the OpenClaw generator copies its modules unchanged into the catalog ([openclaw.md](../../../skills/openclaw/docs/openclaw.md#the-catalog)). What the calls do on the robot is in [robot.md](../../robot/docs/robot.md#sdk-and-dds-usage) and [vision.md](../../vision/docs/vision.md#object-detection).

## The package

| Module | Holds | Used here by |
|---|---|---|
| `services/sdk/channel.py` | `init(interface)`, `subscribe(topic, msg_type, on_message)` and `subscribe_state(on_message)`, with the DDS domain, the queue length and `SPORT_STATE_TOPIC` | `services.backend.dds`, the real robot backend |
| `services/sdk/clients.py` | `sport_client()`, `avoid_client()` and the avoidance guard `require_avoidance(avoid)`, with `AVOID_SWITCH_WAIT_S` | the real robot backend |
| `services/sdk/state.py` | `fields(msg)`: a `rt/sportmodestate` message as plain state fields; `derive_posture` and its two thresholds; `to_float` | the real robot backend |
| `services/sdk/camera.py` | `video_client()`, `grab(video, on_failed)`, `decode(data)`, `GrabFailed`, with `CAMERA_TIMEOUT_S` and `GRAB_ATTEMPTS` | `RealDetector` |
| `services/sdk/yolo.py` | `load(weights)` and `detect(model, image, targets)`, with `IMGSZ` and `CONF` | `RealDetector` |
| `services/sdk/boxes.py` | `classify_box`, `floor_distance_m`, `bottom_row_px`, `angle_deg` and the camera model constants | `yolo.py`, the stub camera |
| `services/sdk/result.py` | `DetectResult` | the vision protocol, the detectors |
| `services/sdk/constants.py` | `CMD_PERIOD_S`, `SPORT_CLIENT_TIMEOUT_S`, `STATE_WAIT_S` | the robot service, its protocol and client |

Each module needs only the standard library and this package; SDK and detector imports are inside functions. `services.sdk` imports no other project package, not even `contract`, and reads no environment variable: the network interface and the weights path are arguments.

`constants.py` and `result.py` are the only modules a skill process of this system loads, through the client surfaces. The others stay off it, and only the robot package may import the clients and only the vision package the camera and YOLO calls, enforced by import contracts ([testing.md](../../../tests/docs/testing.md#import-boundaries)).

## What each side adds

The package has no per-process state and raises none of this system's errors, so each caller keeps its own:

| | This system | OpenClaw's direct runtime |
|---|---|---|
| DDS init | once per process under a lock, interface from `GO2_IFACE`, timed ([backend.md](../../backend/docs/backend.md#dds-init)) | once per process, interface written in by the generator |
| Refused guard | `StartupFailed`: the robot service exits | `motion_rejected`: the skill does not move |
| State reads | `StateStore`, `RobotState`, plus the obstacle distances from `rt/utlidar/range_info` | its own wait for a new message, plus `seq` |
| Camera and model | kept for the service's lifetime; `CameraUnavailable`, `BadFrame` | created on every call; `camera_unavailable`, `bad_frame` |

A caller initialises DDS before `clients`, `camera.video_client()` or a subscription.

## Design decisions

- **The SDK calls both systems make are one package that the catalog copies unchanged** (user decision). The avoidance guard, the client set-up, the state mapping, the camera grab and the best-box rule existed twice, so a fix after a robot run could reach one system and not the other, which would show up in the study as a difference between the systems. It is a package of its own, not part of `services.backend`, because the catalog holds no `contract` code and `services.backend` needs `contract`. Rejected: two copies kept in step by reading constants out of source files (it covered the values, not the code around them); the catalog importing this repository's package (the catalog must run without this system).
- **The package returns plain values and leaves errors, caching and logging to its callers.** `require_avoidance` returns the reason the robot must not move, `grab` reports each failed attempt to `on_failed`, and `decode` returns `None` for a bad frame. Each system turns those into its own error codes and log lines, so neither depends on the other's.
- **The state mapping reads every value it can** (user decision): numeric text, booleans, numpy and ctypes values all become numbers. Accepting them costs nothing, and a `null` would hide a value the robot sent. Rejected: `null` for a value of an unexpected type.
- **The subscription to `rt/utlidar/range_info` stays in the real robot backend.** The catalog reports no obstacle distances, so the topic is not a call both systems make.

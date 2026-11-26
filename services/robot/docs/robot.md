# The robot

The Go2 EDU side of the system: what the code assumes about the robot, how it talks to it through the Unitree SDK over DDS, how state is sampled and turned into a posture, and the supervised checklist that verifies all of this on the robot. The skill contract (invocation, response schema, error codes, policies) is in [contract.md](../../../contract/docs/contract.md), the robot service, the lease and the stub backend in [service.md](service.md), the skills in [skills.md](../../../skills/docs/skills.md); stopping the robot is in [safety.md](../../../docs/safety.md); installing the SDK is in [setup.md](../../../docs/setup.md).

**Status: the real backend has run on the robot under supervision** (26 tasks on 2026-10-29, normal CLI from the lab machine). The [checklist](#supervised-robot-checklist) is partly worked through: the [results](#results) table lists what was measured and the [known issues](#known-issues) the causes of what failed. Everything else on this page that depends on the robot's behaviour stays *unverified*.

## Robot facts

- **Unitree Go2 EDU**, controlled directly through the Unitree SDK2 Python bindings (`unitree_sdk2py`) over CycloneDDS. No ROS.
- Reached over a wired Ethernet interface, on the robot's subnet (usually `192.168.123.x`; the robot is `192.168.123.161`). The interface name is a config value (`robot.network_interface`), never hardcoded ([setup.md](../../../docs/setup.md#2-network-interface)).
- DDS domain 0.
- The IMU and sport mode are assumed available through `SportModeState` on topic `rt/sportmodestate` (*unverified*).
- **SDK action calls return when the command is accepted, not when the motion ends.** This is why `sit` and `stretch` wait after their call ([settle waits](#settle-waits)).
- The robot's low-level contact person is Achiya ([project.md](../../../docs/project.md)); ask him about SDK topics and state fields. Odometry is available relative to the power-on pose; its source and accuracy are *unverified* (checklist item 2).

## SDK and DDS usage

All SDK use is in `services/robot/backends/real.py` and, for the camera, `services/vision/detectors/real.py` (run only by the [vision service](../../vision/docs/vision.md#vision-service)), selected by `GO2_BACKEND=real` in the process that uses it: the [robot service](service.md#robot-service) and the utilities `stop_move` and `read_state`, each through the backend object `backends.load()` returns ([service.md](service.md#robot-backends)). A skill process never touches DDS; an import-linter contract forbids it ([skills.md](../../../skills/docs/skills.md#no-side-effects-on-import)). The dispatcher itself never imports the SDK ([architecture.md](../../../docs/architecture.md#process-model)); every SDK import is inside a function, so importing any `skills` or `robot` module needs only the standard library ([skills.md](../../../skills/docs/skills.md#no-side-effects-on-import)).

| What | How |
|---|---|
| DDS init | `ChannelFactoryInitialize(0, $GO2_IFACE)`, once per process, before anything touches DDS: `services.backend.dds.init_dds()` ([backend.md](../../backend/docs/backend.md#dds-init)), called by `real.subscribe_state()` and `real.get_sport_client()`: in the robot service once at its start, and in a utility (`RealBackend.init_dds()`) before its own sample and sport client. A utility reports its time, including the import of the SDK channel module and failed attempts, as `timing.dds_init_ms` ([contract.md](../../../contract/docs/contract.md#response-schema)). An empty `GO2_IFACE` gives `backend_not_configured`. The real detector calls the same `init_dds`. |
| Sport client | `real.get_sport_client()`: `SportClient()`, `SetTimeout(SPORT_CLIENT_TIMEOUT_S)` (5.0 s, tunable, `services/robot/protocol.py`), `Init()`. One in the robot service, created at its start and used for every primitive and every stop; one in each `stop_move` process, whose creation it reports as `timing.client_init_ms`. A call that waits for a reply (`StopMove`, `StandDown`, `Stretch`, `StandUp`, `BalanceStand`) returns a non-zero code after this long without one; it must fit inside the skill's timeout ([contract.md](../../../contract/docs/contract.md#policies)). Replies are matched per request id and `Move` never waits for one, so the service's `stop` is not queued behind a running primitive. |
| Calls used | `Move(vx, vy, vyaw)`, `StopMove()`, `StandDown()`, `Stretch()`, `StandUp()`, `BalanceStand()`. `StandUp` raises the robot to a locked stand; `BalanceStand` puts it in balance mode, ready to `Move`; the `stand` skill calls them in that order ([skills.md](../../../skills/docs/skills.md); *unverified* on the robot). Each returns an int; 0 is success, anything else is an `sdk_error` with the code in `observations.sdk_ret`. A call that raises in the service is `sdk_exception`, after which the service sends `StopMove`. |
| Camera | `VideoClient`, `SetTimeout(CAMERA_TIMEOUT_S)`, `Init()` once in the vision service, then `GetImageSample()` → JPEG bytes per request, decoded with OpenCV. Error 3104 and any other non-zero code is `camera_unavailable`, never retried. |
| State | `ChannelSubscriber("rt/sportmodestate", SportModeState_)`, queue length `SUBSCRIBER_QUEUE_LEN`, created by `real.subscribe_state(callback)`: once in the robot service, and in each `read_state` or `stop_move` process ([state sampling](#state-sampling)). |

### Real backend

`RealBackend` in `services/robot/backends/real.py` is the robot's [backend object](service.md#robot-backends). For the robot service, `start_source()` subscribes to `rt/sportmodestate` (DDS init first) and `motion(store)` creates the one `SportClient`, with real time (`abort.wait`) as the motion clock. For a utility, `init_dds()`, `sport_client()` (a fresh `SportClient`), `sample_state()` (its own subscription, made at the first sample) and `sleep()` (`time.sleep`). It imports no sim or stub code; the SDK only inside functions.

Constants are module-level in `services/robot/backends/real.py`, except the detector ones ([object detection](../../vision/docs/vision.md#object-detection)) and `SPORT_CLIENT_TIMEOUT_S`. The robot and vision services initialise DDS once per service run; each utility process initialises it once per call ([service.md](service.md#design-decisions)).

### Motion

`walk` is closed loop on `position`: it asks the [robot service](service.md#robot-service) for one `move` primitive at `VELOCITY_MPS` (`walk.py`) with a distance target (below), capped at `distance_m / VELOCITY_MPS × CAP_FACTOR + CAP_S` ([skills.md](../../../skills/docs/skills.md)); the open-loop fallback runs the travel time plus a fixed lead time `LEAD_S` (1.1 s, tunable, `LINEAR_S` in `ramp.py`) that makes up for the start ramp. The service's motion loop sends `Move` every `CMD_PERIOD_S` (0.1 s, `services/robot/protocol.py`) until the target is reached or the time is up, then `StopMove()`. The skill's `position_delta` expectation checks the planar distance between `state_before` and `state_after` afterwards.

`turn` is closed loop on the robot's `imu_rpy` yaw: its `move` primitive carries a yaw target, and the service's loop sends `Move` at `YAW_RATE_RPS` (1.0 rad/s, `turn.py`) and `StopMove()` after the period in which the measured yaw change reaches the angle minus `YAW_STOP_MARGIN_RAD` (3°, tunable, `services/robot/service.py`) for the coast. The cap is `angle / YAW_RATE_RPS × CAP_FACTOR + CAP_S` (1.25 and 0.5 s, tunable; 2.46 s at 90°). When the latest state is missing or older than `MAX_STATE_AGE_S` (0.3 s, tunable), the turn falls back to open loop: from the start for `angle / YAW_RATE_RPS + LEAD_S` (`LEAD_S` 0.2 s, `YAW_S` in `ramp.py`, turn's lead time, used only here), mid-turn for the remaining angle at `YAW_RATE_RPS` ([service.md](service.md#robot-service)). The closed-loop turn, its margin, cap and age limit are *unverified* on the robot (checklist item 2).

A `move` can also stop on a planar distance target (`distance_m`): the service sends `Move` and `StopMove()` after the period in which the distance of `position` (x, y) from the start position reaches the distance minus `DISTANCE_STOP_MARGIN_M` (0.04 m, tunable, `services/robot/service.py`), with the same age limit and open-loop fallback as the yaw target ([service.md](service.md#robot-service)). Session 1 (2026-11-26) measured: the odometry source is `position` of `rt/sportmodestate` (298 Hz; `rt/utlidar/robot_odom` and `robot_pose` are identical, so one estimator and no cross-check); open-loop walk at 0.3 m/s commanded covered about 70% (steady ~0.21 m/s); start lag ~0.1 s; the coast after `StopMove` is 0.03-0.05 m; 0.2 m/s commanded stalls (the minimum commanded linear speed is ~0.3 m/s); once the odometry crept 0.09 m for 1.3 s after `StopMove` and once it jumped 0.07 m back at standstill. Distance-target `walk` on the robot is *unverified*.

If `Move` returns non-zero, the loop sends `StopMove()` and the skill reports `sdk_error`.

`sit` is `StandDown()` (as in the predecessor skill, not `Sit()`) and `stretch` is the robot's built-in `Stretch()` routine, each an `action` primitive in the service followed by a settle wait in the skill.

**StopMove.** The service sends `StopMove()` through its sport client at the end of every `move`, and whenever motion must end: the dispatcher's `stop` op, the lease's deadline, EOF on the skill's connection, EOF on the dispatcher's control connection, the orphan watchdog, `SIGTERM` and an SDK exception ([lease](service.md#lease)). A lock serialises every `Move` with the abort of its primitive, so no `Move` is sent after the abort; the `StopMove` is sent from the thread that ended the motion. Its code is reported to the dispatcher in the `stop_sent` reply for its own `stop`, and otherwise in the `disarm` reply's `stop_failed` when the lease's latest `StopMove` failed ([robot service](service.md#robot-service)). When the service is hung or dead, the dispatcher runs the fallback `stop_move` utility, a fresh process with its own DDS participant and sport client ([safety.md](../../../docs/safety.md#the-stop-path)).

## State sampling

Robot state is sampled:

- at the start and end of every skill call (`state_before`, `state_after`), through the [robot service](service.md#robot-service);
- by the `stop_move` utility after `StopMove()` and its [settle wait](#settle-waits) (`state_after`), with its own DDS;
- by the `read_state` utility, with its own DDS: `go2 state`, a diagnosis read that bypasses the service. On the real backend it has no range_info subscription, so its `obstacle_m` and `range_info_raw` are `null`. The dispatcher's task-start read goes through the robot service ([loop-and-context.md](../../../dispatcher/docs/loop-and-context.md)).

**How.** One `state_store.StateStore` per subscriber holds the latest `rt/sportmodestate` message. The subscriber callback (`StateStore.put`) only stores the message, numbers it `seq` from 1 and stamps its arrival time; the message is mapped to a `RobotState` when it is read. In the robot service the subscription lives for the whole service run; in a utility it is made at the first sample. A sample waits up to `STATE_WAIT_S` (1.0 s) for a message that arrived *after* the sample was requested (`min_seq` = latest `seq` + 1); if none arrives, it uses the latest earlier message; if there is none at all, the sample fails. A failed sample does not fail the step: it is reported in `state_error` and the state is `null` ([contract.md](../../../contract/docs/contract.md#response-schema)). The robot service also reports the link: `up` while the latest message is at most `LINK_GAP_S` (0.5 s, *tunable*) old, else `down`.

**Fields.** Each sample is a `RobotState` (`contract/schema.py`), which rejects unknown keys, so a new field is added there first ([contract.md](../../../contract/docs/contract.md#response-schema)):

| Field | Source in `SportModeState` (except the two lidar rows) |
|---|---|
| `t` | local `time.time()` when the sample was read |
| `backend` | `"real"` |
| `posture` | derived ([posture rule](#posture-rule)) |
| `mode`, `gait_type` | `mode`, `gait_type` |
| `body_height` | `body_height` (m) |
| `position`, `velocity` | `position`, `velocity` (3 values each); the robot's own estimate, not used in v1 ([odometry](#open-robot-side-questions)) |
| `yaw_speed` | `yaw_speed` |
| `imu_rpy` | `imu_state.rpy` (roll, pitch, yaw) |
| `foot_force` | `foot_force` (4 values) |
| `error_code` | `error_code` |
| `range_info_raw` | latest `rt/utlidar/range_info` point (`geometry_msgs` `PointStamped_`, frame `base_link`) as received: [x front, y left, z right] in metres; a non-finite element becomes `null`; the whole field is `null` when the last point is older than `RANGE_INFO_STALE_S` (0.5 s, *tunable*) or none arrived yet |
| `seq` | the message's number, counted from 1 by the subscriber that received it (the robot service, or the utility's own); not a field of the message |
| `age_ms` | time from the message's arrival at the subscriber to the read |
| `obstacle_m` | `{front, back, left, right}` in metres, derived from `range_info_raw` by `derive_obstacles` in `services/robot/backends/real.py`: front = x, left = y, right = z; a value of 0 or below, above `RANGE_INFO_MAX_M` (5 m, *tunable*) or `null` becomes `null` (unknown); `back` is always `null` (the topic has no back value); `null` as a whole when `range_info_raw` is `null` |

numpy and ctypes values are converted to plain numbers. A missing attribute or a non-finite value becomes `null`; a list field becomes `null` as a whole if any element is bad or its length is wrong.

**Values seen on the robot.** In the 109 standing samples of the supervised run (2026-10-29, all at rest): `mode` 0, `gait_type` 0, `error_code` 100 (meaning undocumented), `foot_force` [0, 0, 0, 0] in every sample, `imu_rpy` roll −0.09 to 0.02 rad and pitch −0.14 to 0.02 rad, `body_height` 0.297–0.324 m. `foot_force` in `rt/sportmodestate` therefore carries no foot load on this robot; `rt/lowstate` also has a `foot_force` field (*unverified*). No sitting, moving or fallen sample exists yet. The stub reports these standing values and assumed ones for the rest ([service.md](service.md#robot-faults)).

**Obstacle distances.** `SportModeState.range_obstacle` is always 0 on this firmware, with the robot's own avoidance on or off (supervised, 2026-11-26), so `obstacle_m` comes from `rt/utlidar/range_info`, about 15 Hz in 0.05 m steps. The robot service subscribes to it for its lifetime, next to `rt/sportmodestate`, and each state sample carries the latest point; the utilities' own reads (`read_state`) hold no such subscription and report `obstacle_m` and `range_info_raw` as `null`. Values are reported as-is, with no offset correction: approximately from the body surface (front: about from the camera lens), rough, about ±0.2 m. Measured: with a wall about 1 m from the body centre front reads 0.75; with a wall 0.5 m to the left of the centre left reads 0.40-0.45 and right reads 0.65-0.70 for a wall 0.5 m to the right. *Unverified:* the right side reads about 0.2 m more than the left at the same 0.5 m (not corrected), the value in open space ("nothing seen"), and any back distance (none exists).

The dispatcher reads each step's `state_before` and `state_after` to check preconditions, run fault detection (`imu_rpy` tilt, `mode`) on every dispatched step and, for a step with outcome `ok`, check the skill's `expect` and give a verdict; a `failed` verdict drops the rest of the plan and replans ([loop-and-context.md](../../../dispatcher/docs/loop-and-context.md#verification)). The fault thresholds are *unverified* on the robot ([fault signatures](#open-robot-side-questions)). Of the state, the model sees only the derived posture and `obstacle_m`; a detected fault or a missed goal reaches it as a fixed text on the step line ([loop-and-context.md](../../../dispatcher/docs/loop-and-context.md#user-message)).

### Working assumptions

The robot service rests on these assumptions, none yet checked on the robot (checklist items 11 to 13). If a supervised run contradicts one, the design consequence is revisited.

- **`Move` commands stop arriving.** Assumed, as the worst case: the Go2 keeps its last velocity until a `StopMove` arrives. Consequence: every loss path (lease connection closed, deadline, control connection closed, dispatcher death, service death) ends in an explicit `StopMove`, warm from the service or from the fallback `stop_move`; between a service crash and the fallback stop (about 1 s) the robot may keep moving.

- **Cable unplug and replug.** Assumed: a long-lived CycloneDDS participant recovers by itself once the interface is back with its address. Consequence: the service has no logic to re-create its participant or subscription. A link that does not recover shows as `link` `down` and growing `age_ms` in every read, and as failed SDK calls in the skills; the operator restarts the dispatcher.
- **`rt/sportmodestate` rate.** Assumed: at least 50 Hz. Consequence: the latest message is always recent enough for a state read; the `min_seq` wait is short, and `age_ms` in every sample shows the real freshness. The sim source publishes at the same 50 Hz.
- **Callback cost.** Assumed: storing the latest message holds the GIL for microseconds, so the DDS callback and the service's connection threads do not delay each other measurably. Consequence: one service process with plain threads, no separate process or thread priorities.
- **Warm `StopMove` round trip.** Assumed: tens of milliseconds from the service's `stop` handler to the robot's reply. Consequence: the dispatcher's wait for `stop_sent` is 500 ms (tunable), well above it, so a missed reply means a hung service, not a slow robot. Checked by `stop_call_ms` in the `stop_sent` reply and the dispatcher's kill-to-stop time in run logs (checklist item 12).
- **Fallback beside a hung service.** Assumed: the fallback `stop_move` process can send `StopMove` through its own participant and sport client while a hung service still holds its sport client. Consequence: no handover between them; the dispatcher kills the service and runs the fallback without waiting for the service to release anything (checklist item 13).
- **10 Hz loop jitter.** Assumed: under 20 ms, with the state callback only storing the latest message. Consequence: the motion loop is a plain thread in the service, with no separate process or thread priority. Not measured; uneven walks or turns on the robot would be the signal to log `Move` send times.

## Posture rule

`derive_posture(body_height, mode)` in `services/robot/backends/real.py` is the only place posture is derived from a state sample; the stub stores posture directly in its state file. `body_height` below `POSTURE_SITTING_MAX_M` is `sitting`, at or above `POSTURE_STANDING_MIN_M` is `standing`; in between or `null` is `unknown`.

`mode` is passed in but not used yet, so the rule can switch to `mode` after the checklist without touching any caller. Both thresholds are *tunable* and *unverified*; checklist items 1 and 7 decide them. If neither `body_height` nor `mode` separates sitting from standing, joint angles from `rt/lowstate` (motor `q`) are the fallback source (*unverified*). How posture and obstacle distances are carried through a task and shown to the model: [loop-and-context.md](../../../dispatcher/docs/loop-and-context.md#user-message).

## Settle waits

Because an SDK action call returns when the command is accepted, a skill waits after a **successful** call so that `state_after` is sampled with the robot at rest:

`sit` after `StandDown()`, `stretch` after `Stretch()` and `stop_move` after `StopMove()`, each for `SETTLE_S` in its module.

The waits are guesses, *tunable* and *unverified*; checklist items 3 and 7 measure them. They are included in `timing.exec_ms` and must fit inside the skill's timeout ([contract.md](../../../contract/docs/contract.md#policies)).

## Open robot-side questions

The list of open questions with owners is in [roadmap.md](../../../docs/roadmap.md#open-questions) and [pending human work](../../../docs/roadmap.md#pending-human-work). What they mean on the robot side, and what v1 does meanwhile:

- **Odometry.** The robot provides odometry relative to the pose at power-on, which is its origin. `SportModeState` has `position` and `velocity`, and Go2 topic lists include `rt/utlidar/robot_odom` and `rt/utlidar/robot_pose`; which of these carries the estimate, and its accuracy and drift, are *unverified* (checklist item 2). Session 1 found `position` of `rt/sportmodestate` to be the source ([Motion](#motion)). Every sample logs `position` and `velocity`; `walk` is verified by the position delta between `state_before` and `state_after`, so the power-on origin does not matter for it. A geofence would need a recorded start pose ([roadmap.md](../../../docs/roadmap.md#future-ideas)).
- **`stand` stands the robot up after `sit`.** It calls `StandUp()` then `BalanceStand()` and waits ([skills.md](../../../skills/docs/skills.md)); the remote is the fallback if it fails. The real calls are *unverified* (checklist item 14). On the stub, `go2 --reset-stub` also restores the posture.
- **`Move` while sitting.** v1 treats a non-zero return code as `sdk_error` (the stub returns 1). The SDK sends `Move` without waiting for a reply (`SportClient.Move` uses `_CallNoReply`), so it returns 0 once sent and 3102 only if the send fails: the robot itself cannot refuse it with a code, and `walk` and `turn` most likely report `ok` while nothing moved. Checklist item 8 confirms it.
- **Fault signatures.** What a fall, a stuck robot or a refused command looks like in the state sample is not measured. The stub's [robot faults](service.md#robot-faults) assume a fall shows as roll near π/2, `mode` 7 (damping) and a low `body_height`, and a stuck robot as zero `velocity` with `Move` still returning 0. The dispatcher's fault detection uses these assumptions (`FALLEN_TILT_RAD`, `FAULT_MODES`, [loop-and-context.md](../../../dispatcher/docs/loop-and-context.md#verification)). A supervised fall is not planned; the first accidental one in a run log (checklist item 9), or Unitree's documentation of `mode`, settles it.
- **Kill-to-stop latency** and whether the sport service stops by itself when `Move` commands stop arriving: [safety.md](../../../docs/safety.md#between-kill-and-stopmove). Checklist item 5 measures the latency.
- **The Python patch version to pin** for the real backend (the lab machine runs 3.10.12): [setup.md](../../../docs/setup.md#lab-machine-real-robot).

## Design decisions

- **Posture is derived from sampled state, never inferred from the last skill.** A skill can fail, be killed, or be followed by a manual stand-up with the remote; only the robot's state says what it is doing now. One function holds the rule, so it changes in one place.
- **The stub's `StandUp` leaves the robot standing.** The stub's postures are only `standing` and `sitting` (`contract/stub.py`), and `Move` needs `standing`, so `StandUp` alone makes the stub walkable although the real robot is in a locked stand until `BalanceStand`. Modelling the locked stand needs a third posture in the contract; not built (the `stand` skill sends both).
- **Fixed settle waits after `StandDown` and `Stretch`**, rather than waiting for the state to settle: simple and inspectable; the values are tuned from the checklist.
- **The network interface is never hardcoded.** A blank `robot.network_interface` with `robot.backend = "real"` is a config error, so the backend never guesses an interface.
- **A fixed lead time compensates the start ramp of open-loop motion.** In a supervised run, six `turn 90°` (1.6 s commanded) covered 72.6–81.0° by the robot's own `imu_rpy` yaw (mean ~78°, ~0.2 s short at 1 rad/s), and three `walk forward 1 m` (3.3 s commanded) covered 0.59–0.72 m by `position` (mean ~0.67 m, ~1.1 s short at 0.3 m/s); coasting after `StopMove` adds only 1–3° or 0.01 m. The cause is the acceleration ramp at the start of each `Move` sequence, so `LEAD_S` (walk 1.1 s, turn 0.2 s, both from `services/robot/ramp.py`) is added to the commanded time of `walk` and of turn's open-loop fallback; the stub models the same values as dead time ([service.md](service.md#stub-backend)). The budget's motion cost stays the commanded distance or angle; `duration_s` reports the longer time. A constant offset was chosen over a gain only as a single-parameter start: all data is at 90° and 1 m, so the two cannot be separated yet ([roadmap](../../../docs/roadmap.md#open-questions)). Closed-loop control on position followed once the odometry source was known (next decision).
- **`turn` is closed loop on `imu_rpy` yaw, stopping early by a fixed margin.** The yaw read by the same `rt/sportmodestate` message measured the shortfall above, so it can end the turn at any angle instead of a lead time fitted at 90°; the 3° margin covers the measured 1–3° coast. The robot's start ramp lengthens the turn, so the cap (`CAP_FACTOR`, `CAP_S`) allows about 0.9 s more than the nominal time at 90°. The control law, the shortfall policy and the open-loop fallback on stale yaw, with their rejected alternatives, are in [skills.md](../../../skills/docs/skills.md#design-decisions).
- **Obstacle distances come from `rt/utlidar/range_info`, held by one subscription for the service's lifetime.** `SportModeState.range_obstacle` is empty on this firmware. `range_info` is already reduced per direction, so the sample path needs no processing; the latest point is kept with its receive time and a point older than `RANGE_INFO_STALE_S` gives `null` in every direction, never a stale distance. The raw 3 values are logged next to the derived `obstacle_m` so a correction can be re-derived. Rejected: a subscription per state read (about 70 ms plus DDS discovery on every read); sectors from the `rt/utlidar/cloud_base` point cloud (processing in the sample path, sparse sides); an offset correction (the camera's `distance_m` is from the lens, and the planner should see one rough convention).
- **Translation is not estimated from commanded velocity.** Dead reckoning restates the walk skill's own open-loop assumption, so it is not a measurement. The robot's own measurement-based estimator is acceptable, with a drift tolerance, if it turns out usable. The stub's pose does integrate commanded velocity, but only as a simulation of that estimator for offline runs ([service.md](service.md#stub-backend)).

## Supervised robot checklist

Run this on the lab machine with `robot.backend = "real"`, **in this order**, with the robot **standing**, the Ethernet link to the robot secured, the area clear and the remote (e-stop) in hand. Read [safety.md](../../../docs/safety.md) first.

Commands use `go2` with a real-backend config. Run a step as a one-step task, or run the skill by hand ([skills.md](../../../skills/docs/skills.md#running-a-skill-by-hand)), whichever is easier to observe. The run log has every state sample and timing ([run-log.md](../../../dispatcher/docs/run-log.md)). State samples do not include `rt/lowstate`, `rt/utlidar/robot_odom` or `rt/utlidar/robot_pose`; read those with a separate DDS subscriber.

1. `go2 state` returns within about 1 s. Record `mode`, `body_height` and `position` while standing. Also record the joint angles (motor `q`) from `rt/lowstate` (fallback posture source).
2. `walk` forward a measured 1 m; `turn` left 90°. Measure the walked distance on the floor (ground truth) and check the angle visually. Record `position` and `imu_rpy` from `state_before` / `state_after` in the run log, and `rt/utlidar/robot_odom` and `rt/utlidar/robot_pose` before and after the walk. Compare each position delta with ground truth (decides the odometry source, accuracy and drift).
3. `stretch` from standing. Measure how long the routine takes (tunes `SETTLE_S` in `stretch.py`). Record `mode` from `state_after` in the run log: it confirms the `mode: 0` that `stretch` expects at rest after the routine, or corrects it ([expectations](../../../contract/docs/contract.md#expectations-and-preconditions)).
4. `detect_object` with target `person`, with a person in view. Check position and `distance_m` against the person's measured floor distance from the camera lens.
5. Operator `stop` during a 3 m walk. **Measure** kill-to-stop latency from the run log ([safety.md](../../../docs/safety.md#measured-latency)), plus the observed time. Record it; there is no pass threshold.
6. Step timeout during a walk: temporarily set the module constants `MOTION_BASE_S = 0` and `MOTION_FACTOR = 0.5` in `skills/runtime/motion.py` (they apply to `turn` too). The robot must stop and the step outcome must be `timeout`. Restore the values afterwards.
7. `sit`. Measure how long `StandDown` takes (tunes `SETTLE_S` in `sit.py`). Then `go2 state`: record `mode` and `body_height` while sitting, and the joint angles (motor `q`) from `rt/lowstate` (decides the [posture rule](#posture-rule)). Also record `mode` from the `sit` step's `state_after` in the run log: a steady sitting value lets `sit` expect `mode: <value>` beside `posture: sitting` ([expectations](../../../contract/docs/contract.md#expectations-and-preconditions)), and confirms or corrects the stub's `MODE_SITTING` (5, *unverified*).
8. `walk` while sitting. Record the SDK return code and what the robot does (answers `Move` while sitting).
9. Stand the robot up with the remote. Throughout the checklist, if the robot falls or goes into damping by itself, record `mode` and `imu_rpy` from the step's `state_after` in the run log and from `go2 state` before standing it up (settles `FAULT_MODES` and `FALLEN_TILT_RAD`, [fault signatures](#open-robot-side-questions)). Never induce a fall on purpose.
10. Obstacle distances. Verified 2026-11-26: `range_obstacle` is always 0; `rt/utlidar/range_info` gives front, left and right ([obstacle distances](#state-sampling)). Still open: the value in open space, the right-side offset (about 0.2 m more than left), and whether any back distance exists. `go2 state` cannot show it (it bypasses the service). In an open room, run a supervised `go2 run` and read `range_info_raw` and `obstacle_m` from a step's `state_before` or `state_after` in the run log.

11. Robot service (needs the robot standing). With the dispatcher running, read the state 20 times in a row through the service and record `seq` and `age_ms`: the `seq` increase per second is the message rate (assumed ≥ 50 Hz), and `age_ms` should stay below 20 ms. Then unplug the Ethernet cable for about 5 s and plug it back in, without restarting anything: record whether reads show `link` `down` during the gap and `up` with growing `seq` afterwards (assumed: the participant recovers by itself). See [working assumptions](#working-assumptions).
12. Warm-stop latency (needs the robot standing). Operator `stop` during a 3 m walk, five times. Record `stop_call_ms` from the service's `stop_sent` reply and the dispatcher's kill-to-stop time from the run log, and check that the stop went through the service, not the fallback. Assumed: tens of ms, well under the 500 ms `stop_sent` wait. Also time from the video or by eye when the robot stops moving.
13. Fallback stop beside a hung service (needs the robot standing). Start a 3 m walk by hand under a lease (`python -m services.robot.lease`, [skills.md](../../../skills/docs/skills.md#running-a-skill-by-hand)); after about 1 s run `kill -STOP <service pid>`, then `python -m services.robot.stop_move '{}'`. The robot must stop; record `stop_call_ms` and `sdk_ret` from its response. Then `kill -9` the service. Assumed: the fallback works while the hung service holds its sport client.
14. `stand` (needs the robot sitting, e.g. after item 7, person at the robot). Run `stand`, then a short `walk`. Record the real `StandUp` and `BalanceStand` durations, whether `SETTLE_S` in `stand.py` is enough for the `walk` to move, whether a wait is needed between the two calls, and what `StandUp` does from lying or fallen (only if the robot is already lying; do not provoke a fall). Confirms or corrects the stub's `STAND_UP_S`, `BALANCE_STAND_S` and its ignoring of a fallen robot.

### Results

Record each result here: date, measured value or observation, and what was changed because of it. Then move the resulting fact into the section of this page it belongs to (or the owning document), update the constant in code if a value changed, and remove the resolved item from [roadmap.md](../../../docs/roadmap.md).

| # | Date | Result / value | Follow-up |
|---|---|---|---|
| 1 | 2026-10-29 | Standing: `body_height` 0.297–0.324 m, `mode` 0, over 109 state samples; all derived `standing`. `go2 state` time, `position` and motor `q` not recorded. | Sitting values (item 7) still needed before the thresholds can be set. |
| 2 | | | |
| 3 | | | |
| 4 | | | |
| 5 | 2026-10-29 | Successful `stop_move` (3 of 8 calls; 1 operator stop, 2 step timeouts): `stop_call_ms` 891–900 ms, from utility start, so DDS init and client creation included ([reading records without `dds_init_ms`](../../../contract/docs/contract.md#response-schema)), `total_ms` 1404–1428 ms (includes the 0.5 s settle wait and the state sample). Observed time not recorded. | The other 5 calls failed from link loss ([known issues](#known-issues)). |
| 6 | | | |
| 7 | | | |
| 8 | | | |
| 9 | | | |
| 10 | | | |
| 11 | | | |

### Known issues

Causes of the failures in the supervised runs of 2026-10-29. None is a defect in the stop design.

- **Link loss.** The Ethernet cable between the lab machine and the robot was unstable and disconnected. This caused every `Exception: channel factory init error.` (`stop_move` 5 times, `walk` once, `detect_object` twice), every `StopMove returned 3104` at the end of a `turn` (`sdk_error`) and every `GetImageSample returned 3104` (`camera_unavailable`).
- **`turn` 90° killed by its step timeout at 12.36 s** (3 times). The same link loss lost the `StopMove` reply, and the old 10 s `SPORT_CLIENT_TIMEOUT_S` waited past the step timeout. Fixed since: the reply timeout is now 5 s and fits inside every sport-client process timeout, so a lost reply ends as `sdk_error`, not a kill ([contract.md](../../../contract/docs/contract.md#policies)).
- **Every skill needs the robot link, `stop_move` included.** With the link down no software stop reaches the robot; the physical e-stop is the stop ([safety.md](../../../docs/safety.md)).
- **A distance target is closed loop on `position`, stopping early by a fixed margin.** Session 1 showed open-loop walk covering ~70% of the commanded distance at ~0.21 m/s steady, which a start-lag constant cannot fix and a gain would only fit to one floor and battery state without a measured distance; the closed loop reads the one odometry source the robot has. The margin `DISTANCE_STOP_MARGIN_M` is seeded from the 0.03-0.05 m coast. The odometry creep (0.09 m after `StopMove`) and the 0.07 m jump back are not filtered: the stop decision uses the first read that reaches the goal, and the reply reports the distance at that stop. Rejected: a gain on the commanded time (no measured distance, drifts with floor and battery); the `utlidar` odometry topics as a second source (identical to `position`).

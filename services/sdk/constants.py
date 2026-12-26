"""The robot values read outside this package's own calls: by both systems, and by the client surfaces a skill process
loads (services/sdk/docs/sdk.md). Literals only."""

from __future__ import annotations

CMD_PERIOD_S = 0.1  # Move period of a walk or turn (10 Hz)
SPORT_CLIENT_TIMEOUT_S = 5.0  # SDK reply wait of the sport and avoid clients (tunable, services/robot/docs/service.md)
STATE_WAIT_S = 1.0  # longest wait for a message newer than the request (services/robot/docs/robot.md)

# The Go2's start ramp per axis, calibrated on the robot (services/robot/docs/robot.md): the commanded time each Move
# sequence loses before covering ground. Walk and turn add it as lead time; the sim models it as dead time (service.md).
LINEAR_RAMP_S = 1.1  # walk (tunable)
YAW_RAMP_S = 0.2  # turn, used only by its open-loop fallback (tunable)

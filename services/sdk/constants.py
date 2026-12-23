"""The robot values read outside this package's own calls: by both systems, and by the client surfaces a skill process
loads (services/sdk/docs/sdk.md). Literals only."""

from __future__ import annotations

CMD_PERIOD_S = 0.1  # Move period of a walk or turn (10 Hz)
SPORT_CLIENT_TIMEOUT_S = 5.0  # SDK reply wait of the sport and avoid clients (tunable, services/robot/docs/service.md)
STATE_WAIT_S = 1.0  # longest wait for a message newer than the request (services/robot/docs/robot.md)

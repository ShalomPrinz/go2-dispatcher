"""The robot service (services/robot/docs/service.md): a long-running process, the only long-lived DDS owner of
the robot's sport state and motion. It keeps the latest state message from its backend
(services/robot/backends, loaded once), answers state reads and stream subscriptions on a Unix socket, and runs motion
primitives for the armed step's lease through the backend's one sport client, which also sends every stop.

    python -m services.robot.service

Started by the dispatcher; prints one ``ready`` line on stdout once it accepts connections. ``__main__`` is the
process, ``server`` a connection, ``fields`` its request fields, ``motion`` the motion loop, ``lease`` the lease and
every stop."""

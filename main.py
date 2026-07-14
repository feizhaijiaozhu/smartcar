import argparse
import time

from controller import LineTrackingController
from event_log import EventLog
from hardware import SimulatedLineRobot, TrackSensorReader, YahboomRobot
from runtime_settings import RuntimeSettings
from web_server import start_web_server


def parse_args():
    parser = argparse.ArgumentParser(description="Line tracking controller for Yahboom 4WD Raspberry Pi car.")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8090)
    parser.add_argument("--simulate", action="store_true", help="Run without GPIO using simulated line sensor data.")
    parser.add_argument("--max-steps", type=int, default=None)
    parser.add_argument("--exit-on-finish", action="store_true", help="Exit when line tracking finishes.")
    return parser.parse_args()


def make_robot_factories(simulate: bool, event_log):
    if simulate:
        return (lambda: SimulatedLineRobot()), (lambda: SimulatedLineRobot())
    return (lambda: YahboomRobot(event_log=event_log)), (lambda: TrackSensorReader(event_log=event_log))


def main():
    args = parse_args()

    settings = RuntimeSettings()
    if args.max_steps is not None:
        settings.update_from_dict({"max_steps": args.max_steps})
    event_log = EventLog(
        max_bytes=settings.log_max_bytes,
        backup_count=settings.log_backup_count,
        min_level=settings.log_level,
    )

    robot_factory, track_sensor_factory = make_robot_factories(args.simulate, event_log)

    controller = LineTrackingController(
        robot_factory=robot_factory,
        max_steps=args.max_steps,
        settings=settings,
        event_log=event_log,
        track_sensor_factory=track_sensor_factory,
    )

    def handle_control(command, payload=None):
        if command == "start":
            return controller.start()
        if command == "stop":
            return controller.stop()
        if command == "manual":
            return controller.manual_motion((payload or {}).get("action", ""))
        return {"ok": False, "status": controller.state()["status"], "message": "Unknown command: %s" % command}

    server, _thread = start_web_server(
        args.host,
        args.port,
        controller.state,
        control_handler=handle_control,
        settings_handler=controller.update_settings,
        logs_provider=controller.logs_since,
        sensor_refresh_handler=controller.refresh_track_sensors,
    )
    print("Control page: http://192.168.50.1:%d/" % args.port, flush=True)

    try:
        if args.exit_on_finish:
            controller.start()
            controller.wait()
            return
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("Stopping.", flush=True)
    finally:
        controller.shutdown()
        server.shutdown()


if __name__ == "__main__":
    main()

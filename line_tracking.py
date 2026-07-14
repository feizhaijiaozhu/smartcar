import math
import threading
import time
from dataclasses import dataclass
from typing import Dict, List, Optional

import config
from line_control import LineRecoveryManager, MotorCommand, PdLineController
from track_processing import LineErrorEstimator, LineEstimate, SENSOR_ORDER, TrackSignalFilter


@dataclass
class Pose:
    x: float = 0.0
    y: float = 0.0
    heading_deg: float = 0.0


class LinePathEstimator:
    def __init__(self):
        self.trajectory: List[Dict[str, float]] = []

    def record_pose(self, pose: Pose) -> None:
        self.trajectory.append(self.pose_to_dict(pose))

    def project_motion(self, pose: Pose, distance_cm: float) -> Pose:
        heading = math.radians(pose.heading_deg)
        return Pose(
            x=pose.x + math.cos(heading) * distance_cm,
            y=pose.y + math.sin(heading) * distance_cm,
            heading_deg=pose.heading_deg,
        )

    def rotate_pose(self, pose: Pose, delta_deg: float) -> Pose:
        return Pose(pose.x, pose.y, self.normalize_angle(pose.heading_deg + delta_deg))

    @staticmethod
    def normalize_angle(angle_deg: float) -> float:
        angle = angle_deg % 360.0
        return angle - 360.0 if angle >= 180.0 else angle

    @staticmethod
    def pose_to_dict(pose: Pose) -> Dict[str, float]:
        return {
            "x": round(pose.x, 2),
            "y": round(pose.y, 2),
            "heading_deg": round(pose.heading_deg, 2),
        }


@dataclass
class TrackReading:
    raw: Dict[str, int]
    black: Dict[str, bool]

    @classmethod
    def from_raw_values(cls, values, black_level: int = config.TRACK_BLACK_LEVEL):
        return cls.from_raw(dict(zip(SENSOR_ORDER, values)), black_level=black_level)

    @classmethod
    def from_raw(cls, raw: Dict[str, int], black_level: int = config.TRACK_BLACK_LEVEL):
        normalized = {name: int(raw.get(name, 1)) for name in SENSOR_ORDER}
        black = {name: normalized[name] == int(black_level) for name in SENSOR_ORDER}
        return cls(raw=normalized, black=black)

    def to_dict(self) -> Dict[str, object]:
        return {"raw": dict(self.raw), "black": dict(self.black)}


@dataclass
class LineTrackingResult:
    status: str
    steps: int


class LineTrackingNavigator:
    """Ordinary filtered PD line tracking with bounded line-loss recovery."""

    def __init__(
        self,
        robot,
        settings_provider=None,
        path_estimator: Optional[LinePathEstimator] = None,
        max_steps: Optional[int] = None,
        state_callback=None,
        stop_event: Optional[threading.Event] = None,
        event_log=None,
        clock=time.monotonic,
        loop_delay_sec=None,
    ):
        self.robot = robot
        self.settings_provider = settings_provider or _default_settings
        self.path_estimator = path_estimator or LinePathEstimator()
        self.max_steps = None if max_steps is None else int(max_steps)
        self.state_callback = state_callback
        self.stop_event = stop_event or threading.Event()
        self.event_log = event_log
        self.clock = clock
        self.loop_delay_override = loop_delay_sec
        self.pose = Pose()
        self.status = "idle"
        self.steps = 0
        self.last_action = "idle"
        self.last_raw = TrackReading.from_raw_values([1, 1, 1, 1])
        self.last_filtered = None
        self.last_estimate = LineEstimate(0.0, 0.0, False, False)
        self.last_motor_command = MotorCommand(0, 0, "idle")
        self.last_recovery = {"phase": "tracking", "turn_side": ""}
        self._filter = None
        self._filter_window = None
        self._estimator = LineErrorEstimator()
        self._recovery = None
        self._recovery_signature = None
        self._motor = PdLineController()
        self._last_cycle_at = None
        self._lost_at = None
        self._motor_lock = threading.Lock()
        self.path_estimator.record_pose(self.pose)

    def run(self) -> LineTrackingResult:
        self.status = "running"
        self._log("INFO", "line tracking started", continuous=self.max_steps is None)
        self._publish()
        try:
            while not self.stop_event.is_set():
                if self.max_steps is not None and self.steps >= self.max_steps:
                    self.status = "mapped"
                    break
                self.step_once()
                if self.status == "recovery_failed":
                    break
                delay = self._settings().get("line_loop_delay_sec", config.LINE_LOOP_DELAY_SEC)
                if self.loop_delay_override is not None:
                    delay = self.loop_delay_override
                if delay > 0:
                    time.sleep(float(delay))
            if self.stop_event.is_set():
                self.status = "stopped"
        finally:
            with self._motor_lock:
                self.robot.stop()
            self._publish()
        return LineTrackingResult(self.status, self.steps)

    def step_once(self, now: Optional[float] = None) -> None:
        settings = self._settings()
        self._ensure_pipeline(settings)
        now = self.clock() if now is None else float(now)
        dt = float(settings["line_loop_delay_sec"])
        if self._last_cycle_at is not None:
            dt = max(0.001, now - self._last_cycle_at)
        self._last_cycle_at = now
        self.steps += 1

        reading = self.robot.read_track_sensors()
        if not isinstance(reading, TrackReading):
            reading = TrackReading.from_raw(reading)
        filtered = self._filter.update(reading)
        estimate = self._estimator.update(filtered, dt)
        command = self._choose_motor_command(estimate, settings, now)

        self.last_raw = reading
        self.last_filtered = filtered
        self.last_estimate = estimate
        self.last_motor_command = command
        self.last_action = command.action
        if self._apply_motor_command(command):
            self.status = "running"
            self._integrate_motion(command, settings)
        self._log_cycle(settings)
        self._publish()

    def request_stop(self) -> None:
        self.stop_event.set()
        self.status = "stopped"
        self.last_action = "stop"
        with self._motor_lock:
            self.robot.stop()
        self._publish()

    def snapshot(self) -> Dict[str, object]:
        track = self.last_raw.to_dict()
        track["filtered"] = self.last_filtered.to_dict() if self.last_filtered is not None else {}
        return {
            "status": self.status,
            "pose": LinePathEstimator.pose_to_dict(self.pose),
            "trajectory": list(self.path_estimator.trajectory),
            "last_action": self.last_action,
            "mode": "line",
            "track": track,
            "line_tracking": {
                "phase": self.status,
                "decision": self.last_motor_command.to_dict(),
            },
            "line_control": {
                "estimate": self.last_estimate.to_dict(),
                "motor": self.last_motor_command.to_dict(),
            },
            "recovery": dict(self.last_recovery),
        }

    def _settings(self) -> Dict[str, object]:
        return dict(self.settings_provider())

    def _ensure_pipeline(self, settings: Dict[str, object]) -> None:
        window = int(settings["filter_window"])
        if self._filter is None or self._filter_window != window:
            self._filter = TrackSignalFilter(window)
            self._filter_window = window
            self._estimator = LineErrorEstimator()
        recovery_signature = (
            float(settings["lost_hold_seconds"]),
            float(settings["recovery_sweep_seconds"]),
            int(settings["recovery_max_sweeps"]),
        )
        if self._recovery is None or self._recovery_signature != recovery_signature:
            self._recovery = LineRecoveryManager(*recovery_signature)
            self._recovery_signature = recovery_signature

    def _choose_motor_command(self, estimate, settings, now) -> MotorCommand:
        if estimate.line_visible:
            self._lost_at = None
            self.last_recovery = {"phase": "tracking", "turn_side": ""}
            return self._motor.compute(estimate, settings)
        if self._lost_at is None:
            self._lost_at = now
        lost_elapsed = now - self._lost_at
        recovery = self._recovery.update(False, self._estimator.previous_error, lost_elapsed)
        self.last_recovery = recovery.to_dict()
        if recovery.phase == "failed":
            self.status = "recovery_failed"
            self._log("ERROR", "line recovery failed", elapsed=round(lost_elapsed, 3))
            return MotorCommand(0, 0, "recovery:failed")
        return self._motor.recovery_command(recovery, settings, self.last_motor_command)

    def _integrate_motion(self, command: MotorCommand, settings: Dict[str, object]) -> None:
        average_speed = (command.left_speed + command.right_speed) / 2.0
        base = max(1.0, float(settings["line_base_speed"]))
        distance = max(0.0, average_speed / base * float(settings["line_step_distance_cm"]))
        delta = (command.right_speed - command.left_speed) / max(1.0, float(settings["line_max_speed"]))
        self.pose = self.path_estimator.rotate_pose(
            self.pose, delta * float(settings["line_turn_deg_per_error"])
        )
        self.pose = self.path_estimator.project_motion(self.pose, distance)
        self.path_estimator.record_pose(self.pose)

    def _apply_motor_command(self, command: MotorCommand) -> bool:
        with self._motor_lock:
            if self.stop_event.is_set():
                self.status = "stopped"
                self.last_action = "stop"
                self.robot.stop()
                return False
            if self.status == "recovery_failed":
                self.robot.stop()
                return False
            self.robot.drive_tank(command.left_speed, command.right_speed)
            return True

    def _log_cycle(self, settings: Dict[str, object]) -> None:
        interval = max(1, int(settings.get("log_sample_interval", 10)))
        if self.steps % interval == 0:
            self._log(
                "DEBUG",
                "line cycle",
                step=self.steps,
                raw=self.last_raw.raw,
                filtered=self.last_filtered.to_dict(),
                estimate=self.last_estimate.to_dict(),
                motor=self.last_motor_command.to_dict(),
                recovery=self.last_recovery,
            )

    def _publish(self) -> None:
        if self.state_callback is not None:
            self.state_callback(self.snapshot())

    def _log(self, level: str, message: str, **data) -> None:
        if self.event_log is not None:
            self.event_log.add(level, message, component="line_tracking", **data)


def _default_settings() -> Dict[str, object]:
    return {
        "line_base_speed": config.LINE_BASE_SPEED,
        "line_min_speed": config.LINE_MIN_SPEED,
        "line_max_speed": config.LINE_MAX_SPEED,
        "line_kp": config.LINE_KP,
        "line_kd": config.LINE_KD,
        "line_loop_delay_sec": config.LINE_LOOP_DELAY_SEC,
        "line_step_distance_cm": config.LINE_STEP_DISTANCE_CM,
        "line_turn_deg_per_error": config.LINE_TURN_DEG_PER_ERROR,
        "filter_window": config.FILTER_WINDOW,
        "curve_slowdown": config.CURVE_SLOWDOWN,
        "left_motor_trim": config.LEFT_MOTOR_TRIM,
        "right_motor_trim": config.RIGHT_MOTOR_TRIM,
        "lost_hold_seconds": config.LOST_HOLD_SECONDS,
        "recovery_sweep_seconds": config.RECOVERY_SWEEP_SECONDS,
        "recovery_max_sweeps": config.RECOVERY_MAX_SWEEPS,
        "line_recovery_speed": config.LINE_RECOVERY_SPEED,
        "log_sample_interval": config.LOG_SAMPLE_INTERVAL,
    }

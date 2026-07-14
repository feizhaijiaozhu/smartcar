import json
import threading
from pathlib import Path

import config


class RuntimeSettings:
    """Thread-safe, persisted settings shared by Web and the control loop."""

    NUMERIC_FIELDS = {
        "max_steps": (1, 1000000),
        "line_base_speed": (0, 100),
        "line_min_speed": (0, 100),
        "line_max_speed": (0, 100),
        "line_kp": (0.0, 40.0),
        "line_kd": (0.0, 20.0),
        "line_loop_delay_sec": (0.005, 0.25),
        "line_step_distance_cm": (0.1, 20.0),
        "line_turn_deg_per_error": (0.0, 45.0),
        "line_recovery_speed": (0, 100),
        "filter_window": (1, 15),
        "curve_slowdown": (0.0, 60.0),
        "left_motor_trim": (0.5, 1.5),
        "right_motor_trim": (0.5, 1.5),
        "lost_hold_seconds": (0.0, 2.0),
        "recovery_sweep_seconds": (0.05, 5.0),
        "recovery_max_sweeps": (1, 30),
        "log_sample_interval": (1, 1000),
        "log_max_bytes": (1024, 100 * 1024 * 1024),
        "log_backup_count": (1, 20),
    }
    MODES = {"line"}

    def __init__(self, path=None):
        self.path = Path(path) if path is not None else Path(__file__).resolve().parent / "runtime_settings.json"
        self._lock = threading.RLock()
        self.mode = "line"
        self.max_steps = 200
        self.line_base_speed = config.LINE_BASE_SPEED
        self.line_min_speed = config.LINE_MIN_SPEED
        self.line_max_speed = config.LINE_MAX_SPEED
        self.line_kp = config.LINE_KP
        self.line_kd = config.LINE_KD
        self.line_loop_delay_sec = config.LINE_LOOP_DELAY_SEC
        self.line_step_distance_cm = config.LINE_STEP_DISTANCE_CM
        self.line_turn_deg_per_error = config.LINE_TURN_DEG_PER_ERROR
        self.line_recovery_speed = config.LINE_RECOVERY_SPEED
        self.filter_window = config.FILTER_WINDOW
        self.curve_slowdown = config.CURVE_SLOWDOWN
        self.left_motor_trim = config.LEFT_MOTOR_TRIM
        self.right_motor_trim = config.RIGHT_MOTOR_TRIM
        self.lost_hold_seconds = config.LOST_HOLD_SECONDS
        self.recovery_sweep_seconds = config.RECOVERY_SWEEP_SECONDS
        self.recovery_max_sweeps = config.RECOVERY_MAX_SWEEPS
        self.log_level = config.LOG_LEVEL
        self.log_sample_interval = config.LOG_SAMPLE_INTERVAL
        self.log_max_bytes = config.LOG_MAX_BYTES
        self.log_backup_count = config.LOG_BACKUP_COUNT
        self.load()

    def update_from_dict(self, values):
        with self._lock:
            candidate = self.to_dict()
            if "mode" in values:
                mode = str(values["mode"]).strip().lower()
                if mode not in self.MODES:
                    raise ValueError("mode must be line")
                candidate["mode"] = "line"
            for name, bounds in self.NUMERIC_FIELDS.items():
                if name in values:
                    candidate[name] = self._coerce_value(values[name], bounds)
            if "log_level" in values:
                level = str(values["log_level"]).strip().upper()
                if level not in {"DEBUG", "INFO", "WARN", "ERROR"}:
                    raise ValueError("log_level must be DEBUG, INFO, WARN, or ERROR")
                candidate["log_level"] = level
            self._validate(candidate)
            for name, value in candidate.items():
                setattr(self, name, value)
            self.apply_to_config()
            if any(name in candidate for name in values):
                self.save()
            return {name: candidate[name] for name in values if name in candidate}

    def _validate(self, values):
        if values["line_min_speed"] > values["line_base_speed"]:
            raise ValueError("line_min_speed must not exceed line_base_speed")
        if values["line_base_speed"] > values["line_max_speed"]:
            raise ValueError("line_base_speed must not exceed line_max_speed")
        if int(values["filter_window"]) % 2 == 0:
            raise ValueError("filter_window must be odd")

    def apply_to_config(self):
        config.DEFAULT_MODE = "line"
        config.LINE_BASE_SPEED = int(self.line_base_speed)
        config.LINE_MIN_SPEED = int(self.line_min_speed)
        config.LINE_MAX_SPEED = int(self.line_max_speed)
        config.LINE_KP = float(self.line_kp)
        config.LINE_KD = float(self.line_kd)
        config.LINE_LOOP_DELAY_SEC = float(self.line_loop_delay_sec)
        config.LINE_STEP_DISTANCE_CM = float(self.line_step_distance_cm)
        config.LINE_TURN_DEG_PER_ERROR = float(self.line_turn_deg_per_error)
        config.LINE_RECOVERY_SPEED = int(self.line_recovery_speed)
        config.FILTER_WINDOW = int(self.filter_window)
        config.CURVE_SLOWDOWN = float(self.curve_slowdown)
        config.LEFT_MOTOR_TRIM = float(self.left_motor_trim)
        config.RIGHT_MOTOR_TRIM = float(self.right_motor_trim)
        config.LOST_HOLD_SECONDS = float(self.lost_hold_seconds)
        config.RECOVERY_SWEEP_SECONDS = float(self.recovery_sweep_seconds)
        config.RECOVERY_MAX_SWEEPS = int(self.recovery_max_sweeps)
        config.LOG_LEVEL = str(self.log_level)
        config.LOG_SAMPLE_INTERVAL = int(self.log_sample_interval)
        config.LOG_MAX_BYTES = int(self.log_max_bytes)
        config.LOG_BACKUP_COUNT = int(self.log_backup_count)

    def to_dict(self):
        with self._lock:
            return {
                "mode": "line",
                "max_steps": self.max_steps,
                "line_base_speed": self.line_base_speed,
                "line_min_speed": self.line_min_speed,
                "line_max_speed": self.line_max_speed,
                "line_kp": self.line_kp,
                "line_kd": self.line_kd,
                "line_loop_delay_sec": self.line_loop_delay_sec,
                "line_step_distance_cm": self.line_step_distance_cm,
                "line_turn_deg_per_error": self.line_turn_deg_per_error,
                "line_recovery_speed": self.line_recovery_speed,
                "filter_window": self.filter_window,
                "curve_slowdown": self.curve_slowdown,
                "left_motor_trim": self.left_motor_trim,
                "right_motor_trim": self.right_motor_trim,
                "lost_hold_seconds": self.lost_hold_seconds,
                "recovery_sweep_seconds": self.recovery_sweep_seconds,
                "recovery_max_sweeps": self.recovery_max_sweeps,
                "log_level": self.log_level,
                "log_sample_interval": self.log_sample_interval,
                "log_max_bytes": self.log_max_bytes,
                "log_backup_count": self.log_backup_count,
            }

    def snapshot(self):
        with self._lock:
            return dict(self.to_dict())

    def load(self):
        if not self.path.exists():
            self.apply_to_config()
            return
        try:
            with self.path.open("r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            self.apply_to_config()
            return
        if isinstance(data, dict):
            allowed = set(self.to_dict().keys())
            values = {key: data[key] for key in data.keys() & allowed}
            if values.get("mode") != "line":
                values.pop("mode", None)
            self.update_from_dict(values)
        self.apply_to_config()

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.path.with_suffix(self.path.suffix + ".tmp")
        with tmp_path.open("w", encoding="utf-8") as handle:
            json.dump(self.to_dict(), handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        tmp_path.replace(self.path)

    @staticmethod
    def _coerce_value(raw_value, bounds):
        low, high = bounds
        if isinstance(low, int) and isinstance(high, int):
            value = int(raw_value)
        else:
            value = float(raw_value)
        return min(high, max(low, value))

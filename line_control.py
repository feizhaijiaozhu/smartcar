from dataclasses import dataclass


@dataclass
class MotorCommand:
    left_speed: int
    right_speed: int
    action: str
    correction: float = 0.0

    def to_dict(self):
        return {
            "left_speed": self.left_speed,
            "right_speed": self.right_speed,
            "action": self.action,
            "correction": round(self.correction, 3),
        }


@dataclass
class RecoveryDecision:
    phase: str
    turn_side: str = ""

    def to_dict(self):
        return {"phase": self.phase, "turn_side": self.turn_side}


class PdLineController:
    """Turns filtered line error into a bounded tank command."""

    def compute(self, estimate, settings) -> MotorCommand:
        curve_ratio = min(1.0, abs(float(estimate.error)) / 3.0)
        base_speed = float(settings["line_base_speed"]) - curve_ratio * float(settings["curve_slowdown"])
        base_speed = max(float(settings["line_min_speed"]), base_speed)
        correction = (
            float(settings["line_kp"]) * float(estimate.error)
            + float(settings["line_kd"]) * float(estimate.derivative)
        )
        limit = float(settings["line_max_speed"])
        left = _clamp((base_speed + correction) * float(settings["left_motor_trim"]), -limit, limit)
        right = _clamp((base_speed - correction) * float(settings["right_motor_trim"]), -limit, limit)
        return MotorCommand(left, right, "line:pd", correction)

    @staticmethod
    def recovery_command(decision: RecoveryDecision, settings, last_command=None) -> MotorCommand:
        if decision.phase == "hold" and last_command is not None:
            return MotorCommand(
                last_command.left_speed,
                last_command.right_speed,
                "recovery:hold",
                last_command.correction,
            )
        speed = int(settings["line_recovery_speed"])
        minimum = int(settings["line_min_speed"])
        if decision.turn_side == "left":
            return MotorCommand(-minimum, speed, "recovery:search_left")
        return MotorCommand(speed, -minimum, "recovery:search_right")


class LineRecoveryManager:
    """Time-based line recovery that alternates search direction before failing safe."""

    def __init__(self, hold_seconds: float, sweep_seconds: float, max_sweeps: int):
        self.hold_seconds = max(0.0, float(hold_seconds))
        self.sweep_seconds = max(0.001, float(sweep_seconds))
        self.max_sweeps = max(1, int(max_sweeps))

    def update(self, line_visible: bool, last_error: float, elapsed_lost_sec: float) -> RecoveryDecision:
        if line_visible:
            return RecoveryDecision("tracking")
        elapsed_lost_sec = max(0.0, float(elapsed_lost_sec))
        preferred = "left" if float(last_error) < 0 else "right"
        if elapsed_lost_sec <= self.hold_seconds:
            return RecoveryDecision("hold", preferred)
        sweep_index = int((elapsed_lost_sec - self.hold_seconds) / self.sweep_seconds)
        if sweep_index >= self.max_sweeps:
            return RecoveryDecision("failed")
        if sweep_index % 2:
            preferred = "right" if preferred == "left" else "left"
        return RecoveryDecision("search", preferred)

def _clamp(value, low, high) -> int:
    return int(round(min(float(high), max(float(low), float(value)))))

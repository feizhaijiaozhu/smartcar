from collections import deque
from dataclasses import dataclass
from typing import Dict


SENSOR_ORDER = ("left_outer", "left_inner", "right_inner", "right_outer")
SENSOR_WEIGHTS = {
    "left_outer": -3.0,
    "left_inner": -1.0,
    "right_inner": 1.0,
    "right_outer": 3.0,
}


@dataclass
class FilteredTrackReading:
    raw: Dict[str, int]
    black: Dict[str, bool]
    confidence: Dict[str, float]

    def to_dict(self) -> Dict[str, object]:
        return {
            "raw": dict(self.raw),
            "black": dict(self.black),
            "confidence": {name: round(value, 3) for name, value in self.confidence.items()},
        }


@dataclass
class LineEstimate:
    error: float
    derivative: float
    line_visible: bool
    center_visible: bool

    def to_dict(self) -> Dict[str, object]:
        return {
            "error": round(self.error, 3),
            "derivative": round(self.derivative, 3),
            "line_visible": self.line_visible,
            "center_visible": self.center_visible,
        }


class TrackSignalFilter:
    """Per-channel majority filter; a single flipped sample cannot steer the car."""

    def __init__(self, window_size: int = 5):
        window_size = int(window_size)
        if window_size < 1 or window_size % 2 == 0:
            raise ValueError("window_size must be a positive odd number")
        self.window_size = window_size
        self._history = {name: deque(maxlen=window_size) for name in SENSOR_ORDER}

    def update(self, reading) -> FilteredTrackReading:
        confidence = {}
        black = {}
        for name in SENSOR_ORDER:
            history = self._history[name]
            history.append(bool(reading.black[name]))
            ratio = sum(history) / float(len(history))
            confidence[name] = ratio
            black[name] = ratio > 0.5
        return FilteredTrackReading(dict(reading.raw), black, confidence)


class LineErrorEstimator:
    """Converts a stable sensor pattern into lateral error and error velocity."""

    def __init__(self):
        self.previous_error = 0.0

    def update(self, reading: FilteredTrackReading, dt: float) -> LineEstimate:
        active = [SENSOR_WEIGHTS[name] for name in SENSOR_ORDER if reading.black[name]]
        line_visible = bool(active)
        error = sum(active) / len(active) if active else self.previous_error
        derivative = (error - self.previous_error) / max(0.001, float(dt)) if line_visible else 0.0
        if line_visible:
            self.previous_error = error
        center_visible = reading.black["left_inner"] and reading.black["right_inner"]
        return LineEstimate(error, derivative, line_visible, center_visible)

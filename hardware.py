from typing import Iterable, List, Optional, Tuple

import config
from line_tracking import TrackReading


try:
    import RPi.GPIO as GPIO
except ImportError:
    GPIO = None


class YahboomRobot:
    def __init__(self, event_log=None):
        if GPIO is None:
            raise RuntimeError("RPi.GPIO is not available. Run with --simulate on a non-Raspberry Pi machine.")
        self.event_log = event_log
        self._closed = False
        self._pwm_left = None
        self._pwm_right = None
        self._drive_count = 0
        self._init_gpio()

    def read_track_sensors(self) -> TrackReading:
        raw = {
            name: int(GPIO.input(pin))
            for name, pin in config.TRACK_SENSOR_PINS.items()
        }
        reading = TrackReading.from_raw(raw)
        self._log("DEBUG", "track sensors read", raw=reading.raw, black=reading.black)
        return reading

    def drive_tank(self, left_speed: int, right_speed: int) -> None:
        left = self._clamp_motor_speed(left_speed)
        right = self._clamp_motor_speed(right_speed)
        pins = config.MOTOR_PINS
        self._set_motor_direction(pins["IN1"], pins["IN2"], left)
        self._set_motor_direction(pins["IN3"], pins["IN4"], right)
        self._pwm_left.ChangeDutyCycle(abs(left))
        self._pwm_right.ChangeDutyCycle(abs(right))
        self._drive_count += 1
        if self._drive_count % max(1, int(config.LOG_SAMPLE_INTERVAL)) == 0:
            self._log(
                "DEBUG",
                "motor command applied",
                left_speed=left,
                right_speed=right,
                left_duty=abs(left),
                right_duty=abs(right),
            )

    def stop(self) -> None:
        if self._closed:
            return
        self._log("WARN", "stop/brake requested")
        self._brake()

    def cleanup(self) -> None:
        if self._closed:
            return
        self._log("INFO", "cleanup started")
        self.stop()
        if self._pwm_left is not None:
            self._pwm_left.stop()
            self._pwm_left = None
        if self._pwm_right is not None:
            self._pwm_right.stop()
            self._pwm_right = None
        GPIO.cleanup()
        self._closed = True
        self._log("INFO", "cleanup finished")

    def _init_gpio(self) -> None:
        GPIO.setmode(GPIO.BCM)
        GPIO.setwarnings(False)

        pins = config.MOTOR_PINS
        GPIO.setup(pins["ENA"], GPIO.OUT, initial=GPIO.HIGH)
        GPIO.setup(pins["IN1"], GPIO.OUT, initial=GPIO.LOW)
        GPIO.setup(pins["IN2"], GPIO.OUT, initial=GPIO.LOW)
        GPIO.setup(pins["ENB"], GPIO.OUT, initial=GPIO.HIGH)
        GPIO.setup(pins["IN3"], GPIO.OUT, initial=GPIO.LOW)
        GPIO.setup(pins["IN4"], GPIO.OUT, initial=GPIO.LOW)
        for pin in config.TRACK_SENSOR_PINS.values():
            GPIO.setup(pin, GPIO.IN)

        self._pwm_left = self._create_pwm(pins["ENA"], config.PWM_FREQUENCY, "left_motor")
        self._pwm_right = self._create_pwm(pins["ENB"], config.PWM_FREQUENCY, "right_motor")
        self._pwm_left.start(0)
        self._pwm_right.start(0)

    def _create_pwm(self, channel: int, frequency: int, label: str):
        try:
            return GPIO.PWM(channel, frequency)
        except RuntimeError as exc:
            if "PWM object already exists" not in str(exc):
                raise
            self._log("WARN", "pwm channel busy; cleanup and retry", channel=channel, label=label, error=str(exc))
            GPIO.cleanup(channel)
            GPIO.setup(channel, GPIO.OUT, initial=GPIO.LOW)
            return GPIO.PWM(channel, frequency)

    def _brake(self) -> None:
        pins = config.MOTOR_PINS
        GPIO.output(pins["IN1"], GPIO.LOW)
        GPIO.output(pins["IN2"], GPIO.LOW)
        GPIO.output(pins["IN3"], GPIO.LOW)
        GPIO.output(pins["IN4"], GPIO.LOW)
        if self._pwm_left is not None:
            self._pwm_left.ChangeDutyCycle(0)
        if self._pwm_right is not None:
            self._pwm_right.ChangeDutyCycle(0)

    @staticmethod
    def _clamp_motor_speed(speed: int) -> int:
        value = int(round(speed))
        if value > 100:
            return 100
        if value < -100:
            return -100
        return value

    @staticmethod
    def _set_motor_direction(forward_pin: int, backward_pin: int, speed: int) -> None:
        if speed > 0:
            GPIO.output(forward_pin, GPIO.HIGH)
            GPIO.output(backward_pin, GPIO.LOW)
        elif speed < 0:
            GPIO.output(forward_pin, GPIO.LOW)
            GPIO.output(backward_pin, GPIO.HIGH)
        else:
            GPIO.output(forward_pin, GPIO.LOW)
            GPIO.output(backward_pin, GPIO.LOW)

    def _log(self, level: str, message: str, **data) -> None:
        if self.event_log is not None:
            self.event_log.add(level, message, component="hardware", **data)


class TrackSensorReader:
    def __init__(self, event_log=None):
        if GPIO is None:
            raise RuntimeError("RPi.GPIO is not available. Run on the Raspberry Pi to read track sensors.")
        self.event_log = event_log
        self._closed = False
        GPIO.setmode(GPIO.BCM)
        GPIO.setwarnings(False)
        for pin in config.TRACK_SENSOR_PINS.values():
            GPIO.setup(pin, GPIO.IN)

    def read_track_sensors(self) -> TrackReading:
        raw = {
            name: int(GPIO.input(pin))
            for name, pin in config.TRACK_SENSOR_PINS.items()
        }
        reading = TrackReading.from_raw(raw)
        if self.event_log is not None:
            self.event_log.add("DEBUG", "track sensors read", component="hardware", raw=reading.raw, black=reading.black)
        return reading

    def cleanup(self) -> None:
        if self._closed:
            return
        for pin in config.TRACK_SENSOR_PINS.values():
            try:
                GPIO.cleanup(pin)
            except Exception:
                pass
        self._closed = True


class SimulatedLineRobot:
    def __init__(self, samples: Optional[Iterable[TrackReading]] = None):
        self.samples: List[TrackReading] = list(samples) if samples is not None else [
            TrackReading.from_raw_values([1, 0, 0, 1]),
            TrackReading.from_raw_values([1, 0, 1, 1]),
            TrackReading.from_raw_values([1, 0, 0, 1]),
            TrackReading.from_raw_values([1, 1, 0, 1]),
        ]
        self.commands: List[Tuple[object, ...]] = []
        self._last = self.samples[-1] if self.samples else TrackReading.from_raw_values([1, 1, 1, 1])

    def read_track_sensors(self) -> TrackReading:
        if self.samples:
            self._last = self.samples.pop(0)
        self.commands.append(("read_track_sensors", self._last.to_dict()))
        return self._last

    def drive_tank(self, left_speed: int, right_speed: int) -> None:
        self.commands.append(("drive_tank", int(left_speed), int(right_speed)))

    def stop(self) -> None:
        self.commands.append(("stop",))

    def cleanup(self) -> None:
        self.commands.append(("cleanup",))

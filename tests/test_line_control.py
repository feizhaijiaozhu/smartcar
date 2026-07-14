import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from track_processing import LineEstimate


def defaults(**overrides):
    values = {
        "line_base_speed": 36,
        "line_min_speed": 8,
        "line_max_speed": 50,
        "line_kp": 8.0,
        "line_kd": 0.5,
        "curve_slowdown": 12.0,
        "left_motor_trim": 1.0,
        "right_motor_trim": 1.0,
        "line_recovery_speed": 22,
    }
    values.update(overrides)
    return values


class LineControlTests(unittest.TestCase):
    def test_pd_controller_slows_on_curve_and_applies_trim(self):
        from line_control import PdLineController

        command = PdLineController().compute(
            LineEstimate(2.0, 1.0, True, False),
            defaults(right_motor_trim=0.9),
        )

        self.assertGreater(command.left_speed, command.right_speed)
        self.assertLessEqual(abs(command.left_speed), 50)
        self.assertLessEqual(abs(command.right_speed), 45)
        self.assertEqual(command.action, "line:pd")

    def test_pd_controller_drives_straight_for_centered_line(self):
        import inspect

        from line_control import PdLineController

        self.assertEqual(
            str(inspect.signature(PdLineController.compute)),
            "(self, estimate, settings) -> line_control.MotorCommand",
        )
        command = PdLineController().compute(
            LineEstimate(0.0, 0.0, True, True),
            defaults(),
        )

        self.assertEqual(command.left_speed, command.right_speed)
        self.assertGreater(command.left_speed, 0)
        self.assertEqual(command.action, "line:pd")

    def test_recovery_holds_then_searches_then_fails(self):
        from line_control import LineRecoveryManager

        recovery = LineRecoveryManager(hold_seconds=0.1, sweep_seconds=0.2, max_sweeps=2)

        self.assertEqual(recovery.update(False, -1.0, 0.05).phase, "hold")
        self.assertEqual(recovery.update(False, -1.0, 0.15).phase, "search")
        self.assertEqual(recovery.update(False, -1.0, 0.70).phase, "failed")

    def test_recovery_search_mirrors_after_each_sweep(self):
        from line_control import LineRecoveryManager

        recovery = LineRecoveryManager(hold_seconds=0.1, sweep_seconds=0.2, max_sweeps=4)

        first = recovery.update(False, -2.0, 0.15)
        second = recovery.update(False, -2.0, 0.35)

        self.assertEqual(first.turn_side, "left")
        self.assertEqual(second.turn_side, "right")


if __name__ == "__main__":
    unittest.main()

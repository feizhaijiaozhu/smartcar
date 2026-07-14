import sys
import tempfile
import threading
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class LineNavigatorTests(unittest.TestCase):
    @staticmethod
    def stable_settings():
        return {
            "line_base_speed": 32,
            "line_min_speed": 8,
            "line_max_speed": 45,
            "line_kp": 9.0,
            "line_kd": 0.35,
            "line_loop_delay_sec": 0.0,
            "line_step_distance_cm": 2.0,
            "line_turn_deg_per_error": 6.0,
            "filter_window": 1,
            "curve_slowdown": 12.0,
            "left_motor_trim": 1.0,
            "right_motor_trim": 1.0,
            "lost_hold_seconds": 0.1,
            "recovery_sweep_seconds": 0.2,
            "recovery_max_sweeps": 4,
            "line_recovery_speed": 22,
            "log_sample_interval": 10,
        }

    def test_navigator_without_max_steps_waits_for_manual_stop(self):
        from line_tracking import LineTrackingNavigator, TrackReading

        stop_event = threading.Event()

        class ContinuousRobot:
            def __init__(self):
                self.read_count = 0

            def read_track_sensors(self):
                self.read_count += 1
                if self.read_count >= 102:
                    stop_event.set()
                return TrackReading.from_raw_values([1, 0, 0, 1])

            def drive_tank(self, left_speed, right_speed):
                return None

            def stop(self):
                return None

        robot = ContinuousRobot()
        navigator = LineTrackingNavigator(
            robot=robot,
            settings_provider=self.stable_settings,
            stop_event=stop_event,
        )

        result = navigator.run()

        self.assertEqual(result.status, "stopped")
        self.assertGreaterEqual(robot.read_count, 102)

    def test_snapshot_exposes_only_plain_line_control_and_recovery(self):
        from line_tracking import LineTrackingNavigator, TrackReading

        class Robot:
            def read_track_sensors(self):
                return TrackReading.from_raw_values([1, 0, 0, 1])

            def drive_tank(self, left_speed, right_speed):
                return None

            def stop(self):
                return None

        navigator = LineTrackingNavigator(robot=Robot(), settings_provider=self.stable_settings)
        self.assertFalse(hasattr(navigator, "_junction"), "junction pipeline is still present")
        navigator.step_once(now=1.0)
        snapshot = navigator.snapshot()

        self.assertIn("filtered", snapshot["track"])
        self.assertIn("line_control", snapshot)
        self.assertIn("recovery", snapshot)
        self.assertNotIn("junction", snapshot)
        self.assertNotIn("route", snapshot)
        self.assertNotIn("nodes", snapshot["line_tracking"])

    def test_wide_black_pattern_stays_in_plain_pd_control(self):
        from line_tracking import LineTrackingNavigator, TrackReading

        class Robot:
            def __init__(self):
                self.commands = []

            def read_track_sensors(self):
                return TrackReading.from_raw_values([0, 0, 0, 0])

            def drive_tank(self, left_speed, right_speed):
                self.commands.append((left_speed, right_speed))

            def stop(self):
                return None

        robot = Robot()
        navigator = LineTrackingNavigator(robot=robot, settings_provider=self.stable_settings)
        navigator.step_once(now=0.0)

        self.assertEqual(navigator.last_action, "line:pd")
        self.assertEqual(robot.commands[-1][0], robot.commands[-1][1])

    def test_left_bias_guides_line_recovery(self):
        from line_tracking import LineTrackingNavigator, TrackReading

        class Robot:
            def __init__(self):
                self.samples = [
                    TrackReading.from_raw_values([0, 1, 1, 1]),
                    TrackReading.from_raw_values([1, 1, 1, 1]),
                    TrackReading.from_raw_values([1, 1, 1, 1]),
                ]
                self.commands = []

            def read_track_sensors(self):
                return self.samples.pop(0)

            def drive_tank(self, left_speed, right_speed):
                self.commands.append((left_speed, right_speed))

            def stop(self):
                return None

        robot = Robot()
        navigator = LineTrackingNavigator(robot=robot, settings_provider=self.stable_settings)
        navigator.step_once(now=0.0)
        navigator.step_once(now=0.02)
        navigator.step_once(now=0.15)

        self.assertEqual(navigator.last_action, "recovery:search_left")
        self.assertLess(robot.commands[-1][0], robot.commands[-1][1])

    def test_line_return_resets_recovery_to_pd(self):
        from line_tracking import LineTrackingNavigator, TrackReading

        class Robot:
            def __init__(self):
                self.samples = [
                    TrackReading.from_raw_values([1, 1, 0, 1]),
                    TrackReading.from_raw_values([1, 1, 1, 1]),
                    TrackReading.from_raw_values([1, 0, 0, 1]),
                ]

            def read_track_sensors(self):
                return self.samples.pop(0)

            def drive_tank(self, left_speed, right_speed):
                return None

            def stop(self):
                return None

        navigator = LineTrackingNavigator(robot=Robot(), settings_provider=self.stable_settings)
        navigator.step_once(now=0.0)
        navigator.step_once(now=0.02)
        navigator.step_once(now=0.04)

        self.assertEqual(navigator.last_action, "line:pd")
        self.assertEqual(navigator.snapshot()["recovery"]["phase"], "tracking")


class LineIntegrationTests(unittest.TestCase):
    def test_controller_refreshes_track_sensors_while_idle(self):
        from controller import LineTrackingController
        from line_tracking import TrackReading
        from runtime_settings import RuntimeSettings

        class TrackRobot:
            def __init__(self):
                self.actions = []

            def read_track_sensors(self):
                self.actions.append("track")
                return TrackReading.from_raw_values([1, 0, 1, 0])

            def cleanup(self):
                self.actions.append("cleanup")

        with tempfile.TemporaryDirectory() as temp_dir:
            settings = RuntimeSettings(path=Path(temp_dir) / "runtime_settings.json")
            robot = TrackRobot()
            controller = LineTrackingController(robot_factory=lambda: robot, settings=settings)
            response = controller.refresh_track_sensors()
            state = controller.state()

        self.assertTrue(response["ok"])
        self.assertEqual(response["track"]["raw"]["left_inner"], 0)
        self.assertEqual(state["robot"]["track"]["raw"]["right_outer"], 0)
        self.assertEqual(robot.actions, ["track", "cleanup"])

    def test_runtime_settings_and_web_expose_only_plain_line_controls(self):
        from runtime_settings import RuntimeSettings
        from web_server import INDEX_HTML, sensor_state_from_state

        with tempfile.TemporaryDirectory() as temp_dir:
            settings = RuntimeSettings(path=Path(temp_dir) / "runtime_settings.json")
            settings.update_from_dict({"line_base_speed": 31})

        state = {
            "runtime": {"updated_at": 1.0},
            "settings": settings.to_dict(),
            "robot": {
                "track": {
                    "raw": {"left_outer": 1, "left_inner": 0, "right_inner": 0, "right_outer": 1},
                    "black": {"left_outer": False, "left_inner": True, "right_inner": True, "right_outer": False},
                },
                "last_action": "line:pd",
            },
        }
        sensors = sensor_state_from_state(state)

        self.assertEqual(settings.mode, "line")
        self.assertEqual(settings.line_base_speed, 31)
        self.assertEqual(sensors["track"]["raw"]["left_inner"], 0)
        self.assertIn("track-card-left_outer", INDEX_HTML)
        self.assertIn("最大搜索轮", INDEX_HTML)
        self.assertNotIn("路线阶段", INDEX_HTML)
        self.assertNotIn("最短环路", INDEX_HTML)


if __name__ == "__main__":
    unittest.main()

import json
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class RuntimeInterfaceTests(unittest.TestCase):
    def test_runtime_settings_publish_safe_control_snapshot(self):
        from runtime_settings import RuntimeSettings

        with tempfile.TemporaryDirectory() as temp_dir:
            settings = RuntimeSettings(path=Path(temp_dir) / "runtime_settings.json")
            settings.update_from_dict({"line_kp": 8.5, "line_kd": 1.25, "filter_window": 7})
            snapshot = settings.snapshot()

        self.assertEqual(snapshot["line_kp"], 8.5)
        self.assertEqual(snapshot["line_kd"], 1.25)
        self.assertEqual(snapshot["filter_window"], 7)

    def test_runtime_settings_reject_invalid_relationships_without_partial_update(self):
        from runtime_settings import RuntimeSettings

        with tempfile.TemporaryDirectory() as temp_dir:
            settings = RuntimeSettings(path=Path(temp_dir) / "runtime_settings.json")
            before = settings.to_dict()
            with self.assertRaisesRegex(ValueError, "line_min_speed"):
                settings.update_from_dict({"line_min_speed": 60, "line_max_speed": 40})

        self.assertEqual(settings.to_dict(), before)

    def test_filter_window_must_be_odd(self):
        from runtime_settings import RuntimeSettings

        with tempfile.TemporaryDirectory() as temp_dir:
            settings = RuntimeSettings(path=Path(temp_dir) / "runtime_settings.json")
            with self.assertRaisesRegex(ValueError, "filter_window"):
                settings.update_from_dict({"filter_window": 4})

    def test_runtime_settings_are_line_only_and_ignore_old_saved_mode(self):
        from runtime_settings import RuntimeSettings

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "runtime_settings.json"
            path.write_text(
                json.dumps(
                    {
                        "mode": "room",
                        "wall_distance_cm": 28.0,
                        "ultrasonic_timeout_sec": 0.03,
                        "avoid_enabled": True,
                        "ring_min_seconds": 1.5,
                        "line_max_recovery_steps": 12,
                        "line_base_speed": 37,
                    }
                ),
                encoding="utf-8",
            )

            settings = RuntimeSettings(path=path)
            saved = settings.to_dict()

        self.assertEqual(settings.mode, "line")
        self.assertEqual(settings.line_base_speed, 37)
        self.assertNotIn("wall_distance_cm", saved)
        self.assertNotIn("ultrasonic_timeout_sec", saved)
        self.assertNotIn("avoid_enabled", saved)
        self.assertNotIn("ring_min_seconds", saved)
        self.assertNotIn("line_max_recovery_steps", saved)
        with self.assertRaises(ValueError):
            settings.update_from_dict({"mode": "maze"})

    def test_runtime_settings_are_persisted_and_loaded(self):
        from runtime_settings import RuntimeSettings

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "runtime_settings.json"
            first = RuntimeSettings(path=path)
            first.update_from_dict({"line_base_speed": 41, "recovery_max_sweeps": 9, "max_steps": 23})

            second = RuntimeSettings(path=path)

        self.assertEqual(second.mode, "line")
        self.assertEqual(second.line_base_speed, 41)
        self.assertEqual(second.recovery_max_sweeps, 9)
        self.assertEqual(second.max_steps, 23)

    def test_hardware_module_imports_without_gpio_on_development_machine(self):
        import hardware

        self.assertTrue(hasattr(hardware.YahboomRobot, "read_track_sensors"))
        self.assertTrue(hasattr(hardware.YahboomRobot, "drive_tank"))
        self.assertTrue(hasattr(hardware, "TrackSensorReader"))
        self.assertTrue(hasattr(hardware, "SimulatedLineRobot"))

    def test_hardware_robot_surface_is_line_only(self):
        import hardware

        self.assertTrue(hasattr(hardware.YahboomRobot, "read_track_sensors"))
        self.assertTrue(hasattr(hardware.YahboomRobot, "drive_tank"))
        self.assertFalse(hasattr(hardware.YahboomRobot, "scan_decision"))
        self.assertFalse(hasattr(hardware.YahboomRobot, "scan_angle"))
        self.assertFalse(hasattr(hardware.YahboomRobot, "distance_cm"))
        self.assertFalse(hasattr(hardware.YahboomRobot, "read_avoid_sensors"))
        self.assertFalse(hasattr(hardware.YahboomRobot, "travel"))
        self.assertFalse(hasattr(hardware.YahboomRobot, "manual_motion"))

    def test_old_room_and_maze_modules_are_removed(self):
        main_dir = Path(__file__).resolve().parents[1]

        self.assertFalse((main_dir / "navigator.py").exists())
        self.assertFalse((main_dir / "graph.py").exists())
        self.assertFalse((main_dir / "mapper.py").exists())

    def test_simulated_line_robot_returns_track_readings_and_records_commands(self):
        from hardware import SimulatedLineRobot
        from line_tracking import TrackReading

        robot = SimulatedLineRobot(samples=[TrackReading.from_raw_values([1, 0, 0, 1])])

        reading = robot.read_track_sensors()
        robot.drive_tank(12, -8)
        robot.stop()
        robot.cleanup()

        self.assertEqual(reading.raw["left_inner"], 0)
        self.assertIn(("drive_tank", 12, -8), robot.commands)
        self.assertIn(("stop",), robot.commands)
        self.assertIn(("cleanup",), robot.commands)

    def test_simulate_mode_uses_simulated_track_refresh_factory(self):
        import importlib.util

        from hardware import SimulatedLineRobot

        spec = importlib.util.spec_from_file_location("car_main_entry", ROOT / "main.py")
        main_entry = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(main_entry)
        robot_factory, track_sensor_factory = main_entry.make_robot_factories(simulate=True, event_log=None)

        self.assertIsInstance(robot_factory(), SimulatedLineRobot)
        self.assertIsInstance(track_sensor_factory(), SimulatedLineRobot)

    def test_event_log_supports_incremental_reads(self):
        from event_log import EventLog

        with tempfile.TemporaryDirectory() as temp_dir:
            log = EventLog(path=Path(temp_dir) / "robot.log")
            first = log.add("INFO", "one", component="test")
            second = log.add("WARN", "two", component="test")
            third = log.add("ERROR", "three", component="test")

            entries = log.entries_since(first["seq"], limit=1)

        self.assertEqual(entries, [second])
        self.assertEqual(log.entries_since(second["seq"]), [third])

    def test_event_log_rotates_and_tracks_run_identifier(self):
        from event_log import EventLog

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "robot.log"
            log = EventLog(path=path, max_bytes=220, backup_count=2)
            run_id = log.begin_run()
            for index in range(30):
                log.add("INFO", "sample", component="test", index=index, payload="x" * 40)

            entries = log.entries()
            rotated = path.with_name(path.name + ".1")
            rotated_exists = rotated.exists()

        self.assertTrue(run_id)
        self.assertTrue(rotated_exists)
        self.assertEqual(entries[-1]["run_id"], run_id)
        self.assertEqual(log.last_write_error, "")

    def test_event_log_level_can_suppress_or_enable_debug_samples(self):
        from event_log import EventLog

        with tempfile.TemporaryDirectory() as temp_dir:
            log = EventLog(path=Path(temp_dir) / "robot.log", min_level="INFO")
            self.assertIsNone(log.add("DEBUG", "hidden"))
            log.add("INFO", "visible")
            log.set_policy(min_level="DEBUG")
            log.add("DEBUG", "visible debug")

        self.assertEqual([entry["message"] for entry in log.entries()], ["visible", "visible debug"])

    def test_json_helpers_are_serializable(self):
        from web_server import build_json_response, build_logs_response, build_state_response

        body, content_type = build_state_response({"status": "tracking", "value": 3})
        parsed = json.loads(body.decode("utf-8"))
        self.assertEqual(content_type, "application/json; charset=utf-8")
        self.assertEqual(parsed["status"], "tracking")

        body, content_type = build_json_response({"ok": True, "status": "idle"})
        parsed = json.loads(body.decode("utf-8"))
        self.assertTrue(parsed["ok"])
        self.assertEqual(content_type, "application/json; charset=utf-8")

        body, content_type = build_logs_response(
            [{"seq": 1, "message": "old"}, {"seq": 2, "message": "new"}],
            since=1,
            limit=1,
        )
        parsed = json.loads(body.decode("utf-8"))
        self.assertEqual(parsed["logs"], [{"seq": 2, "message": "new"}])
        self.assertEqual(content_type, "application/json; charset=utf-8")

    def test_sensor_response_contains_track_line_state_and_settings(self):
        from web_server import build_sensors_response, sensor_state_from_state

        state = {
            "runtime": {"updated_at": 1.0},
            "settings": {"mode": "line", "line_base_speed": 31},
            "robot": {
                "track": {
                    "raw": {"left_outer": 1, "left_inner": 0, "right_inner": 0, "right_outer": 1},
                    "black": {"left_outer": False, "left_inner": True, "right_inner": True, "right_outer": False},
                },
                "last_action": "line:straight",
            },
            "line_tracking": {"phase": "tracking", "nodes": []},
        }
        sensors = sensor_state_from_state(state)
        body, content_type = build_sensors_response(sensors)
        parsed = json.loads(body.decode("utf-8"))

        self.assertEqual(content_type, "application/json; charset=utf-8")
        self.assertEqual(parsed["track"]["raw"]["left_inner"], 0)
        self.assertEqual(parsed["line_tracking"]["phase"], "tracking")
        self.assertEqual(parsed["settings"]["mode"], "line")
        self.assertEqual(parsed["updated_at"], 1.0)

    def test_web_page_is_focused_on_line_tracking_controls(self):
        from web_server import INDEX_HTML

        self.assertIn("循迹控制台", INDEX_HTML)
        self.assertIn("四路循迹", INDEX_HTML)
        self.assertIn("最大搜索轮", INDEX_HTML)
        self.assertIn("fetch('/sensors.json?refresh=1'", INDEX_HTML)
        self.assertNotIn("超声波", INDEX_HTML)
        self.assertNotIn("手动校准", INDEX_HTML)
        self.assertNotIn("maze", INDEX_HTML)
        self.assertNotIn("room", INDEX_HTML)
        self.assertNotIn("graph", INDEX_HTML)
        self.assertNotIn("mapper", INDEX_HTML)

    def test_manual_web_page_contract(self):
        import web_server

        self.assertTrue(hasattr(web_server, "MANUAL_HTML"), "manual page is not implemented")
        INDEX_HTML = web_server.INDEX_HTML
        MANUAL_HTML = web_server.MANUAL_HTML

        self.assertIn('href="/manual"', INDEX_HTML)
        self.assertIn('src="http://192.168.50.1:8080/?action=stream"', MANUAL_HTML)
        self.assertIn("fetch('/control/manual'", MANUAL_HTML)
        self.assertIn("w: 'forward'", MANUAL_HTML)
        self.assertIn("a: 'left'", MANUAL_HTML)
        self.assertIn("s: 'backward'", MANUAL_HTML)
        self.assertIn("d: 'right'", MANUAL_HTML)
        self.assertIn("}, 180);", MANUAL_HTML)
        self.assertIn("window.addEventListener('blur', stopMotion)", MANUAL_HTML)
        self.assertIn("document.addEventListener('visibilitychange'", MANUAL_HTML)
        self.assertIn("window.addEventListener('pagehide'", MANUAL_HTML)
        self.assertNotIn("data-direction", MANUAL_HTML)
        self.assertNotIn("pointerdown", MANUAL_HTML)

    def test_manual_web_page_uses_main_console_style_without_visible_direction_controls(self):
        from web_server import MANUAL_HTML

        self.assertIn("--panel: #eef1e9", MANUAL_HTML)
        self.assertIn("--paper: #fbfaf3", MANUAL_HTML)
        self.assertIn("grid-template-columns: minmax(0, 1fr) 360px", MANUAL_HTML)
        self.assertNotIn('class="dpad"', MANUAL_HTML)
        self.assertNotIn("dpad-button", MANUAL_HTML)
        self.assertNotIn("drive-stage", MANUAL_HTML)
        self.assertNotIn('class="direction ', MANUAL_HTML)
        self.assertNotIn("<strong>↑ 前进</strong>", MANUAL_HTML)
        self.assertNotIn("<strong>↓ 后退</strong>", MANUAL_HTML)

    def test_plain_tracking_sources_exclude_ring_route_and_visible_direction_controls(self):
        from web_server import INDEX_HTML, MANUAL_HTML

        self.assertFalse((ROOT / "route_policy.py").exists())
        source = "\n".join(
            (ROOT / name).read_text(encoding="utf-8")
            for name in ("config.py", "line_control.py", "line_tracking.py", "runtime_settings.py", "track_processing.py")
        )
        for token in (
            "RingRoutePolicy",
            "JunctionClassifier",
            "ring_min_seconds",
            "route_turn_speed",
            "route_turn_timeout_seconds",
            "junction_confirm_samples",
            "junction_clear_samples",
        ):
            self.assertNotIn(token, source)
            self.assertNotIn(token, INDEX_HTML)
        for token in ("dpad-button", "data-direction", "pointerdown", "pointerup"):
            self.assertNotIn(token, MANUAL_HTML)
        for token in ("keyDirections", "keydown", "keyup", "emergency-stop"):
            self.assertIn(token, MANUAL_HTML)

    def test_web_page_refreshes_track_sensors_before_state_draw(self):
        from web_server import INDEX_HTML

        start = INDEX_HTML.index("async function tickOnce")
        end = INDEX_HTML.index("async function tick()", start)
        script = INDEX_HTML[start:end]

        self.assertIn("fetch('/sensors.json?refresh=1'", script)
        self.assertIn("fetch('/state.json'", script)
        self.assertLess(script.index("sensors.json"), script.index("state.json"))

    def test_web_uses_paired_range_and_number_controls(self):
        from web_server import INDEX_HTML

        self.assertIn('type="range"', INDEX_HTML)
        self.assertIn('data-setting="line_kp"', INDEX_HTML)
        self.assertIn('data-role="slider"', INDEX_HTML)
        self.assertIn('data-role="number"', INDEX_HTML)
        self.assertIn('data-setting="log_max_bytes"', INDEX_HTML)
        self.assertIn('data-setting="log_level"', INDEX_HTML)
        self.assertIn('data-role="select"', INDEX_HTML)
        self.assertIn("bindSettingPairs();", INDEX_HTML)

    def test_web_shows_plain_pd_and_recovery_state(self):
        from web_server import INDEX_HTML

        for token in ("pd-correction", "recovery-phase"):
            self.assertIn(token, INDEX_HTML)
        for token in ("route-phase", "junction-evidence", "最短环路", "进出环速度"):
            self.assertNotIn(token, INDEX_HTML)

    def test_web_rejects_invalid_local_settings_and_preserves_failed_input(self):
        from web_server import INDEX_HTML

        start = INDEX_HTML.index("async function saveSettings")
        end = INDEX_HTML.index("function updateSettingsFields", start)
        script = INDEX_HTML[start:end]

        self.assertIn("validateSettingsPayload(payload)", script)
        self.assertIn("if (!result.ok)", script)
        self.assertLess(script.index("if (!result.ok)"), script.index("await tickOnce()"))
        self.assertIn("return;", script[script.index("if (!result.ok)"):script.index("await tickOnce()")])

    def test_web_keeps_unsaved_slider_pairs_dirty_during_polling(self):
        from web_server import INDEX_HTML

        self.assertIn("pair.dataset.dirty === 'true'", INDEX_HTML)
        self.assertIn("pair.dataset.dirty = 'true'", INDEX_HTML)
        self.assertIn("delete pair.dataset.dirty", INDEX_HTML)


class ControllerTests(unittest.TestCase):
    def make_settings(self):
        from runtime_settings import RuntimeSettings

        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        return RuntimeSettings(path=Path(temp_dir.name) / "runtime_settings.json")

    def test_controller_exposes_line_tracking_state_without_mapping_fields(self):
        from controller import LineTrackingController
        from hardware import SimulatedLineRobot
        from line_tracking import TrackReading

        settings = self.make_settings()
        robot = SimulatedLineRobot(
            samples=[
                TrackReading.from_raw_values([1, 0, 0, 1]),
                TrackReading.from_raw_values([1, 0, 1, 1]),
            ]
        )
        controller = LineTrackingController(robot_factory=lambda: robot, max_steps=2, settings=settings)

        response = controller.start()
        controller.wait(timeout=3.0)
        state = controller.state()

        self.assertTrue(response["ok"])
        self.assertEqual(state["status"], "mapped")
        self.assertEqual(state["robot"]["mode"], "mapped")
        self.assertEqual(state["robot"]["track"]["raw"]["left_inner"], 0)
        self.assertIn("trajectory", state)
        self.assertNotIn("nodes", state["line_tracking"])
        self.assertNotIn("route", state)
        self.assertNotIn("junction", state)
        self.assertNotIn("exit_found", state)
        self.assertNotIn("graph", state)
        self.assertNotIn("mapper", state)
        self.assertNotIn("last_scan", state["robot"])
        self.assertNotIn("avoid", state["robot"])
        self.assertNotIn("angle_test", state["robot"])

    def test_controller_maps_manual_directions_to_tank_drive(self):
        from controller import LineTrackingController
        from hardware import SimulatedLineRobot

        robot = SimulatedLineRobot()
        settings = self.make_settings()
        settings.update_from_dict({"line_base_speed": 42})
        controller = LineTrackingController(robot_factory=lambda: robot, settings=settings)
        self.assertTrue(hasattr(controller, "manual_motion"), "manual controller is not implemented")

        for direction in ("forward", "backward", "left", "right"):
            response = controller.manual_motion(direction)
            self.assertTrue(response["ok"], response)
        controller.manual_motion("stop")

        self.assertEqual(
            [command for command in robot.commands if command[0] == "drive_tank"],
            [
                ("drive_tank", 42, 42),
                ("drive_tank", -42, -42),
                ("drive_tank", -42, 42),
                ("drive_tank", 42, -42),
            ],
        )
        self.assertIn(("stop",), robot.commands)
        self.assertIn(("cleanup",), robot.commands)
        self.assertEqual(controller.state()["robot"]["mode"], "stopped")

    def test_controller_manual_watchdog_stops_and_releases_robot(self):
        import time

        from controller import LineTrackingController
        from hardware import SimulatedLineRobot

        robot = SimulatedLineRobot()
        self.assertIn("manual_timeout_sec", LineTrackingController.__init__.__code__.co_varnames)
        controller = LineTrackingController(
            robot_factory=lambda: robot,
            settings=self.make_settings(),
            manual_timeout_sec=0.05,
        )

        response = controller.manual_motion("forward")
        time.sleep(0.15)

        self.assertTrue(response["ok"])
        self.assertIn(("stop",), robot.commands)
        self.assertIn(("cleanup",), robot.commands)
        self.assertEqual(controller.state()["robot"]["last_action"], "manual_timeout")

    def test_controller_rejects_manual_motion_while_tracking(self):
        import threading

        from controller import LineTrackingController
        from line_tracking import TrackReading

        class BlockingRobot:
            def __init__(self):
                self.release = threading.Event()

            def read_track_sensors(self):
                self.release.wait(2.0)
                return TrackReading.from_raw_values([1, 0, 0, 1])

            def drive_tank(self, left_speed, right_speed):
                return None

            def stop(self):
                self.release.set()

            def cleanup(self):
                return None

        robot = BlockingRobot()
        controller = LineTrackingController(robot_factory=lambda: robot, settings=self.make_settings())
        self.assertTrue(hasattr(controller, "manual_motion"), "manual controller is not implemented")
        controller.start()
        self.assertTrue(controller.wait_until_status("running", timeout=1.0))

        response = controller.manual_motion("forward")
        controller.stop()
        controller.wait(timeout=2.0)

        self.assertFalse(response["ok"])
        self.assertIn("tracking", response["message"].lower())

    def test_controller_updates_line_settings_before_start(self):
        from controller import LineTrackingController
        from hardware import SimulatedLineRobot

        controller = LineTrackingController(robot_factory=lambda: SimulatedLineRobot(), max_steps=3, settings=self.make_settings())

        response = controller.update_settings({"line_base_speed": 44, "max_steps": 9})
        state = controller.state()

        self.assertTrue(response["ok"])
        self.assertEqual(state["settings"]["mode"], "line")
        self.assertEqual(state["settings"]["line_base_speed"], 44)
        self.assertEqual(state["settings"]["max_steps"], 9)
        self.assertTrue(any("settings updated" in entry["message"] for entry in state["logs"]))

    def test_controller_refreshes_track_sensors_while_idle(self):
        from controller import LineTrackingController
        from line_tracking import TrackReading

        class TrackRobot:
            def __init__(self):
                self.actions = []

            def read_track_sensors(self):
                self.actions.append("track")
                return TrackReading.from_raw_values([1, 0, 1, 0])

            def cleanup(self):
                self.actions.append("cleanup")

        robot = TrackRobot()
        controller = LineTrackingController(robot_factory=lambda: robot, settings=self.make_settings())

        response = controller.refresh_track_sensors()
        state = controller.state()

        self.assertTrue(response["ok"])
        self.assertEqual(response["track"]["raw"]["left_inner"], 0)
        self.assertEqual(state["robot"]["track"]["raw"]["right_outer"], 0)
        self.assertEqual(state["robot"]["last_action"], "track_sensor_refresh")
        self.assertEqual(robot.actions, ["track", "cleanup"])

    def test_controller_stop_sets_state_and_calls_robot_stop(self):
        import threading
        from controller import LineTrackingController
        from line_tracking import TrackReading

        class BlockingLineRobot:
            def __init__(self):
                self.actions = []
                self.release = threading.Event()

            def read_track_sensors(self):
                self.actions.append("track")
                self.release.wait(2.0)
                return TrackReading.from_raw_values([1, 0, 0, 1])

            def drive_tank(self, left_speed, right_speed):
                self.actions.append(("drive", left_speed, right_speed))

            def stop(self):
                self.actions.append("stop")
                self.release.set()

            def cleanup(self):
                self.actions.append("cleanup")

        robot = BlockingLineRobot()
        controller = LineTrackingController(robot_factory=lambda: robot, max_steps=10, settings=self.make_settings())
        controller.start()
        self.assertTrue(controller.wait_until_status("running", timeout=1.0))

        response = controller.stop()
        controller.wait(timeout=3.0)

        self.assertTrue(response["ok"])
        self.assertEqual(controller.state()["status"], "stopped")
        self.assertIn("stop", robot.actions)
        first_stop = robot.actions.index("stop")
        self.assertFalse(
            any(isinstance(action, tuple) and action[0] == "drive" for action in robot.actions[first_stop + 1:]),
            robot.actions,
        )

    def test_controller_without_max_steps_runs_until_manual_stop(self):
        import time
        from controller import LineTrackingController
        from line_tracking import TrackReading

        class ContinuousRobot:
            def __init__(self):
                self.actions = []

            def read_track_sensors(self):
                self.actions.append("read")
                return TrackReading.from_raw_values([1, 0, 0, 1])

            def drive_tank(self, left_speed, right_speed):
                self.actions.append(("drive", left_speed, right_speed))

            def stop(self):
                self.actions.append("stop")

            def cleanup(self):
                self.actions.append("cleanup")

        robot = ContinuousRobot()
        controller = LineTrackingController(robot_factory=lambda: robot, settings=self.make_settings())
        controller.update_settings({"line_loop_delay_sec": 0.005})
        self.assertIsNone(controller._build_navigator(robot).max_steps)

        controller.start()
        self.assertTrue(controller.wait_until_status("running", timeout=1.0))
        time.sleep(0.03)
        self.assertTrue(controller.state()["robot"]["worker_alive"])
        response = controller.stop()
        controller.wait(timeout=2.0)

        self.assertTrue(response["ok"])
        self.assertEqual(controller.state()["status"], "stopped")
        self.assertIn("cleanup", robot.actions)

    def test_controller_does_not_start_while_idle_sensor_refresh_owns_gpio(self):
        import threading
        from controller import LineTrackingController
        from hardware import SimulatedLineRobot
        from line_tracking import TrackReading

        class BlockingReader:
            def __init__(self):
                self.started = threading.Event()
                self.release = threading.Event()

            def read_track_sensors(self):
                self.started.set()
                self.release.wait(2.0)
                return TrackReading.from_raw_values([1, 0, 0, 1])

            def cleanup(self):
                return None

        reader = BlockingReader()
        controller = LineTrackingController(
            robot_factory=lambda: SimulatedLineRobot(),
            track_sensor_factory=lambda: reader,
            max_steps=1,
            settings=self.make_settings(),
        )
        refresh_thread = threading.Thread(target=controller.refresh_track_sensors)
        refresh_thread.start()
        self.assertTrue(reader.started.wait(1.0))

        blocked = controller.start()
        reader.release.set()
        refresh_thread.join(2.0)
        started = controller.start()
        controller.wait(2.0)

        self.assertFalse(blocked["ok"])
        self.assertIn("refresh", blocked["message"].lower())
        self.assertTrue(started["ok"])

    def test_controller_releases_robot_resources_before_second_start(self):
        from controller import LineTrackingController
        from line_tracking import TrackReading

        class ExclusiveRobotFactory:
            def __init__(self):
                self.active = False
                self.created = []

            def __call__(self):
                if self.active:
                    raise RuntimeError("A PWM object already exists for this GPIO channel")
                self.active = True
                robot = ExclusiveRobot(self)
                self.created.append(robot)
                return robot

        class ExclusiveRobot:
            def __init__(self, factory):
                self.factory = factory
                self.actions = []

            def read_track_sensors(self):
                self.actions.append("track")
                return TrackReading.from_raw_values([1, 0, 0, 1])

            def drive_tank(self, left_speed, right_speed):
                self.actions.append(("drive", left_speed, right_speed))

            def stop(self):
                self.actions.append("stop")

            def cleanup(self):
                self.actions.append("cleanup")
                self.factory.active = False

        factory = ExclusiveRobotFactory()
        controller = LineTrackingController(robot_factory=factory, max_steps=1, settings=self.make_settings())

        first = controller.start()
        controller.wait(timeout=3.0)
        second = controller.start()
        controller.wait(timeout=3.0)

        self.assertTrue(first["ok"])
        self.assertTrue(second["ok"])
        self.assertEqual(controller.state()["status"], "mapped")
        self.assertEqual(len(factory.created), 2)
        self.assertIn("cleanup", factory.created[0].actions)


if __name__ == "__main__":
    unittest.main()

import copy
import threading
import time
import traceback
from typing import Callable, Dict, Optional

from event_log import EventLog
from line_tracking import LineTrackingNavigator
from runtime_settings import RuntimeSettings


def empty_state(status: str = "idle", settings=None, logs=None) -> Dict[str, object]:
    return {
        "status": status,
        "pose": {"x": 0.0, "y": 0.0, "heading_deg": 0.0},
        "trajectory": [],
        "line_tracking": {"phase": "idle", "decision": {}},
        "runtime": {
            "started_at": None,
            "updated_at": time.time(),
            "elapsed_sec": 0.0,
            "last_error": "",
            "run_id": getattr(logs, "run_id", "") if logs is not None else "",
            "log_write_error": getattr(logs, "last_write_error", "") if logs is not None else "",
        },
        "robot": {
            "mode": "idle",
            "track": {},
            "last_action": "idle",
            "worker_alive": False,
            "stop_requested": False,
        },
        "settings": settings.to_dict() if settings is not None else {},
        "logs": logs.entries() if logs is not None else [],
    }


class LineTrackingController:
    def __init__(
        self,
        robot_factory: Callable[[], object],
        max_steps=None,
        settings=None,
        event_log=None,
        track_sensor_factory=None,
        manual_timeout_sec: float = 0.5,
    ):
        self.robot_factory = robot_factory
        self.track_sensor_factory = track_sensor_factory or robot_factory
        self.settings = settings or RuntimeSettings()
        self.max_steps = None if max_steps is None else int(max_steps)
        if self.max_steps is not None:
            self.settings.max_steps = self.max_steps
        self.event_log = event_log or EventLog()
        self._lock = threading.Lock()
        self._manual_lock = threading.Lock()
        self._state = empty_state(settings=self.settings, logs=self.event_log)
        self._thread: Optional[threading.Thread] = None
        self._robot = None
        self._manual_robot = None
        self._manual_watchdog: Optional[threading.Timer] = None
        self._manual_generation = 0
        self._manual_timeout_sec = float(manual_timeout_sec)
        self._navigator: Optional[LineTrackingNavigator] = None
        self._stop_event = threading.Event()
        self._started_at: Optional[float] = None

    def start(self) -> Dict[str, object]:
        if not self._manual_lock.acquire(blocking=False):
            return {
                "ok": False,
                "status": self.state()["status"],
                "message": "Track sensor refresh is still running; start was not attempted.",
            }
        try:
            self._stop_manual_robot_locked("manual_stop")
            with self._lock:
                if self._thread is not None and self._thread.is_alive():
                    return {"ok": False, "status": self._state["status"], "message": "Line tracking is already running."}
                self._stop_event = threading.Event()
                self.settings.apply_to_config()
                self.event_log.begin_run()
                self._state = empty_state("starting", settings=self.settings, logs=self.event_log)
                self._state["robot"]["mode"] = "arming"
                self._state["runtime"]["started_at"] = time.time()
                self._started_at = self._state["runtime"]["started_at"]
                self.event_log.add(
                    "INFO",
                    "start requested",
                    component="controller",
                    mode="line",
                    settings=self.settings.snapshot(),
                )
                self._thread = threading.Thread(target=self._run_worker, daemon=True)
                self._thread.start()
                return {"ok": True, "status": "starting", "message": "Line tracking started."}
        finally:
            self._manual_lock.release()

    def stop(self) -> Dict[str, object]:
        with self._manual_lock:
            self._stop_manual_robot_locked("manual_stop")
        with self._lock:
            self._stop_event.set()
            robot = self._robot
            navigator = self._navigator
            self._set_state_status_locked("stopping")
            self._state["robot"]["stop_requested"] = True
        if navigator is not None:
            navigator.request_stop()
        if robot is not None:
            robot.stop()
        self.event_log.add("WARN", "stop requested", component="controller")
        with self._lock:
            self._set_state_status_locked("stopped")
            self._state["robot"]["last_action"] = "stop"
            self._state["robot"]["mode"] = "stopped"
        return {"ok": True, "status": "stopped", "message": "Stop signal sent."}

    def manual_motion(self, action: str) -> Dict[str, object]:
        action = str(action or "").strip().lower()
        allowed = {"forward", "backward", "left", "right", "stop"}
        if action not in allowed:
            return {
                "ok": False,
                "status": self.state()["status"],
                "message": "Unknown manual action: %s" % action,
            }
        if not self._manual_lock.acquire(blocking=False):
            return {
                "ok": False,
                "status": self.state()["status"],
                "message": "Another hardware operation is still running.",
            }
        try:
            with self._lock:
                tracking = self._thread is not None and self._thread.is_alive()
            if tracking:
                return {
                    "ok": False,
                    "status": self.state()["status"],
                    "message": "Manual control is unavailable while line tracking is running.",
                }
            if action == "stop":
                self._stop_manual_robot_locked("manual_stop")
                return {"ok": True, "status": "stopped", "message": "Manual control stopped."}

            robot = self._manual_robot
            if robot is None:
                self.settings.apply_to_config()
                robot = self.robot_factory()
                self._manual_robot = robot
            speed = int(round(self.settings.line_base_speed))
            left_speed, right_speed = {
                "forward": (speed, speed),
                "backward": (-speed, -speed),
                "left": (-speed, speed),
                "right": (speed, -speed),
            }[action]
            robot.drive_tank(left_speed, right_speed)
            with self._lock:
                self._set_state_status_locked("manual")
                self._state["robot"]["mode"] = "manual"
                self._state["robot"]["last_action"] = "manual_%s" % action
                self._state["robot"]["stop_requested"] = False
            self.event_log.add(
                "DEBUG",
                "manual motion",
                component="controller",
                action=action,
                left_speed=left_speed,
                right_speed=right_speed,
            )
            self._arm_manual_watchdog_locked()
            return {
                "ok": True,
                "status": "manual",
                "action": action,
                "message": "Manual motion accepted.",
            }
        except Exception as exc:
            self._stop_manual_robot_locked("manual_error")
            self.event_log.add("ERROR", "manual motion failed", component="controller", error=traceback.format_exc())
            return {"ok": False, "status": self.state()["status"], "message": str(exc)}
        finally:
            self._manual_lock.release()

    def state(self) -> Dict[str, object]:
        with self._lock:
            self._refresh_runtime_locked()
            return copy.deepcopy(self._state)

    def update_settings(self, values: Dict[str, object]) -> Dict[str, object]:
        updated = self.settings.update_from_dict(values)
        self.event_log.set_policy(
            min_level=self.settings.log_level,
            max_bytes=self.settings.log_max_bytes,
            backup_count=self.settings.log_backup_count,
        )
        self.event_log.add("INFO", "settings updated", component="controller", updated=updated)
        with self._lock:
            self._state["settings"] = self.settings.to_dict()
            self._state["logs"] = self.event_log.entries()
            self._refresh_runtime_locked()
        return {"ok": True, "status": self.state()["status"], "settings": self.settings.to_dict(), "updated": updated}

    def logs_since(self, since_seq=0, limit=100):
        return self.event_log.entries_since(since_seq, limit=limit)

    def refresh_track_sensors(self) -> Dict[str, object]:
        with self._lock:
            running = self._thread is not None and self._thread.is_alive()
        if running:
            state = self.state()
            return {"ok": True, "status": state["status"], "track": state["robot"].get("track", {})}
        if not self._manual_lock.acquire(blocking=False):
            return {"ok": False, "status": self.state()["status"], "message": "Sensor refresh is already running."}
        robot = None
        try:
            if self._manual_robot is not None:
                return {
                    "ok": False,
                    "status": self.state()["status"],
                    "message": "Manual control owns the motor GPIO.",
                }
            self.settings.apply_to_config()
            robot = self.track_sensor_factory()
            read_track_sensors = getattr(robot, "read_track_sensors", None)
            if read_track_sensors is None:
                raise RuntimeError("Robot does not support track sensors.")
            reading = read_track_sensors()
            track = reading.to_dict() if hasattr(reading, "to_dict") else dict(reading)
            with self._lock:
                robot_state = self._state.setdefault("robot", {})
                robot_state["track"] = track
                robot_state["last_action"] = "track_sensor_refresh"
                self._refresh_runtime_locked()
            self.event_log.add("DEBUG", "track sensors refreshed", component="controller", track=track)
            return {"ok": True, "status": self.state()["status"], "track": track}
        except Exception as exc:
            self.event_log.add("ERROR", "track sensor refresh failed", component="controller", error=traceback.format_exc())
            return {"ok": False, "status": self.state()["status"], "message": str(exc)}
        finally:
            if robot is not None:
                cleanup = getattr(robot, "cleanup", None)
                try:
                    if cleanup is not None:
                        cleanup()
                    else:
                        robot.stop()
                except Exception:
                    self.event_log.add("ERROR", "track sensor refresh cleanup failed", component="controller", error=traceback.format_exc())
            self._manual_lock.release()

    def wait(self, timeout: Optional[float] = None) -> bool:
        thread = self._thread
        if thread is None:
            return True
        thread.join(timeout)
        return not thread.is_alive()

    def wait_until_status(self, status: str, timeout: float = 2.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.state()["status"] == status:
                return True
            time.sleep(0.01)
        return False

    def shutdown(self) -> None:
        self.stop()
        self.wait(timeout=3.0)
        robot = self._robot
        cleanup = getattr(robot, "cleanup", None)
        if cleanup is not None:
            cleanup()

    def _run_worker(self) -> None:
        try:
            robot = self.robot_factory()
            with self._lock:
                self._robot = robot
                self._state["robot"]["mode"] = "ready"
            navigator = self._build_navigator(robot)
            with self._lock:
                self._navigator = navigator
                self._set_state_status_locked("running")
                self._state["robot"]["mode"] = "line"
                self._state["robot"]["worker_alive"] = True
            result = navigator.run()
            with self._lock:
                if self._stop_event.is_set():
                    self._set_state_status_locked("stopped")
                    self._state["robot"]["mode"] = "stopped"
                else:
                    self._set_state_status_locked(result.status)
                    self._state["robot"]["mode"] = result.status
        except Exception:
            with self._lock:
                self._set_state_status_locked("error")
                self._state["runtime"]["last_error"] = traceback.format_exc()
                self._state["robot"]["mode"] = "error"
                self.event_log.add("ERROR", "worker crashed", component="controller", error=self._state["runtime"]["last_error"])
        finally:
            cleanup_error = self._cleanup_robot()
            with self._lock:
                self._navigator = None
                self._state.setdefault("robot", {})["worker_alive"] = False
                if cleanup_error:
                    self._state["runtime"]["last_error"] = cleanup_error

    def _build_navigator(self, robot) -> LineTrackingNavigator:
        return LineTrackingNavigator(
            robot=robot,
            settings_provider=self.settings.snapshot,
            max_steps=self.max_steps,
            state_callback=self._update_from_navigator,
            stop_event=self._stop_event,
            event_log=self.event_log,
        )

    def _update_from_navigator(self, snapshot: Dict[str, object]) -> None:
        with self._lock:
            runtime = self._state.get("runtime", {})
            robot = self._state.get("robot", {})
            self._state.clear()
            self._state.update(copy.deepcopy(snapshot))
            self._state["runtime"] = runtime
            self._state["robot"] = robot
            self._state["settings"] = self.settings.to_dict()
            self._state["logs"] = self.event_log.entries()
            last_action = snapshot.get("last_action")
            if isinstance(last_action, str):
                self._state["robot"]["last_action"] = last_action
            track = snapshot.get("track")
            if isinstance(track, dict):
                self._state["robot"]["track"] = track
            mode = snapshot.get("mode")
            if isinstance(mode, str):
                self._state["robot"]["mode"] = mode
            self._refresh_runtime_locked()

    def _set_state_status_locked(self, status: str) -> None:
        self._state["status"] = status
        self._refresh_runtime_locked()

    def _refresh_runtime_locked(self) -> None:
        now = time.time()
        runtime = self._state.setdefault("runtime", {})
        runtime["updated_at"] = now
        runtime["run_id"] = self.event_log.run_id
        runtime["log_write_error"] = self.event_log.last_write_error
        if self._started_at is not None:
            runtime["elapsed_sec"] = round(now - self._started_at, 2)
        robot = self._state.setdefault("robot", {})
        robot["stop_requested"] = self._stop_event.is_set()
        thread = self._thread
        robot["worker_alive"] = bool(thread is not None and thread.is_alive())
        self._state["settings"] = self.settings.to_dict()
        self._state["logs"] = self.event_log.entries()

    def _cleanup_robot(self) -> str:
        with self._lock:
            robot = self._robot
            self._robot = None
        if robot is None:
            return ""
        try:
            cleanup = getattr(robot, "cleanup", None)
            if cleanup is not None:
                cleanup()
            else:
                robot.stop()
        except Exception:
            return traceback.format_exc()
        return ""

    def _arm_manual_watchdog_locked(self) -> None:
        if self._manual_watchdog is not None:
            self._manual_watchdog.cancel()
        self._manual_generation += 1
        generation = self._manual_generation
        timer = threading.Timer(self._manual_timeout_sec, self._manual_watchdog_expired, args=(generation,))
        timer.daemon = True
        self._manual_watchdog = timer
        timer.start()

    def _manual_watchdog_expired(self, generation: int) -> None:
        with self._manual_lock:
            if generation != self._manual_generation:
                return
            self._stop_manual_robot_locked("manual_timeout")

    def _stop_manual_robot_locked(self, reason: str) -> None:
        self._manual_generation += 1
        timer = self._manual_watchdog
        self._manual_watchdog = None
        if timer is not None:
            timer.cancel()
        robot = self._manual_robot
        self._manual_robot = None
        if robot is not None:
            try:
                robot.stop()
            finally:
                cleanup = getattr(robot, "cleanup", None)
                if cleanup is not None:
                    cleanup()
        with self._lock:
            self._set_state_status_locked("stopped")
            self._state["robot"]["mode"] = "stopped"
            self._state["robot"]["last_action"] = reason
            self._state["robot"]["stop_requested"] = True

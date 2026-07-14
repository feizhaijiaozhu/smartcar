import json
import sys
import threading
import time
from collections import deque
from pathlib import Path
from uuid import uuid4


class EventLog:
    """Thread-safe JSON-lines log with an in-memory tail and bounded files."""

    LEVEL_PRIORITY = {"DEBUG": 10, "INFO": 20, "WARN": 30, "ERROR": 40}

    def __init__(self, path=None, max_entries=500, max_bytes=2 * 1024 * 1024, backup_count=3, min_level="INFO"):
        self.max_entries = max(1, int(max_entries))
        self.entries_buffer = deque(maxlen=self.max_entries)
        self.path = Path(path) if path else Path(__file__).resolve().parent / "robot.log"
        self.max_bytes = max(1024, int(max_bytes))
        self.backup_count = max(1, int(backup_count))
        self.min_level = self._normalize_level(min_level)
        self.sequence = 0
        self.session = uuid4().hex[:12]
        self.run_id = ""
        self.started_at = time.time()
        self.last_write_error = ""
        self._lock = threading.RLock()

    def begin_run(self):
        with self._lock:
            self.run_id = uuid4().hex[:12]
            return self.run_id

    def add(self, level, message, component="system", **data):
        with self._lock:
            level = self._normalize_level(level)
            if self.LEVEL_PRIORITY[level] < self.LEVEL_PRIORITY[self.min_level]:
                return None
            self.sequence += 1
            now = time.time()
            entry = {
                "seq": self.sequence,
                "session": self.session,
                "run_id": self.run_id,
                "time": round(now, 3),
                "elapsed": round(now - self.started_at, 3),
                "level": level,
                "component": component,
                "message": str(message),
                "data": data,
            }
            self.entries_buffer.append(entry)
            self._append_file(entry)
            return entry

    def set_policy(self, min_level=None, max_bytes=None, backup_count=None):
        with self._lock:
            if min_level is not None:
                self.min_level = self._normalize_level(min_level)
            if max_bytes is not None:
                self.max_bytes = max(1024, int(max_bytes))
            if backup_count is not None:
                self.backup_count = max(1, int(backup_count))

    def entries(self):
        with self._lock:
            return list(self.entries_buffer)

    def entries_since(self, since_seq=0, limit=None):
        with self._lock:
            entries = [
                entry for entry in self.entries_buffer
                if int(entry.get("seq", 0)) > int(since_seq or 0)
            ]
            return entries if limit is None else entries[: int(limit)]

    def _append_file(self, entry):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            encoded = json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n"
            self._rotate_if_needed(len(encoded.encode("utf-8")))
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(encoded)
            self.last_write_error = ""
        except OSError as exc:
            self.last_write_error = "%s: %s" % (type(exc).__name__, exc)
            print("EventLog write failed: %s" % self.last_write_error, file=sys.stderr, flush=True)

    def _rotate_if_needed(self, incoming_bytes):
        if not self.path.exists() or self.path.stat().st_size + incoming_bytes <= self.max_bytes:
            return
        oldest = self.path.with_name(self.path.name + ".%d" % self.backup_count)
        if oldest.exists():
            oldest.unlink()
        for index in range(self.backup_count - 1, 0, -1):
            source = self.path.with_name(self.path.name + ".%d" % index)
            target = self.path.with_name(self.path.name + ".%d" % (index + 1))
            if source.exists():
                source.replace(target)
        self.path.replace(self.path.with_name(self.path.name + ".1"))

    @classmethod
    def _normalize_level(cls, level):
        normalized = str(level).upper()
        if normalized not in cls.LEVEL_PRIORITY:
            raise ValueError("unknown log level: %s" % level)
        return normalized

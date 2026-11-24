"""Persistent first-run setup state for the local workspace."""
import json
import os
import threading


class OnboardingState:
    def __init__(self, settings):
        self.settings = settings
        self.path = settings.path.with_name("onboarding.json")
        self._lock = threading.Lock()

    def status(self) -> dict:
        with self._lock:
            state = self._read_or_initialize()
            return {"required": state["required"] and not state["completed"], "completed": state["completed"]}

    def complete(self) -> dict:
        with self._lock:
            state = self._read_or_initialize()
            state["completed"] = True
            self._write(state)
            return {"required": False, "completed": True}

    def _read_or_initialize(self) -> dict:
        if self.path.is_file():
            try:
                value = json.loads(self.path.read_text("utf-8"))
                if isinstance(value, dict) and isinstance(value.get("required"), bool) and isinstance(value.get("completed"), bool):
                    return value
            except (OSError, json.JSONDecodeError):
                pass
        projects = self.settings.path.parent / "projects"
        has_existing_project = any(projects.glob("prj_*/project.json"))
        state = {"required": not self.settings.path.is_file() and not has_existing_project, "completed": False}
        self._write(state)
        return state

    def _write(self, state: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(state, ensure_ascii=False), "utf-8")
        os.replace(temporary, self.path)

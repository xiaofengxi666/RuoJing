"""Settings live in one JSON file under RUOJING_HOME; secrets never leave the process unmasked."""
import copy
import json
import os
import shutil
import threading
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from .quality import Quality

MASK = "***"
SECRET_KEYS = {"api_key"}

DEFAULTS = {
    "llm": {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "api_key": "", "model": "qwen-plus",
            "vision_model": "qwen-vl-max", "temperature": 0.4, "max_tokens": 8192, "max_retries": 3, "max_stream_retries": 2,
            "role_models": {"producer": "", "engineer": "", "qa": "", "summary": ""},
            "task_models": {"routing": "", "focused": "", "complex": ""}},
    "image": {
        "default": "dashscope",
        "dashscope": {"api_key": "", "model": "wanx2.1-t2i-turbo", "base_url": "https://dashscope.aliyuncs.com"},
        "openai": {"api_key": "", "base_url": "https://api.openai.com/v1", "model": "gpt-image-1"},
        "comfyui": {"base_url": "http://127.0.0.1:8188", "checkpoint": "sd_xl_base_1.0.safetensors", "workflow_path": ""},
    },
    "model3d": {
        "default": "parametric",
        "tripo": {"api_key": ""},
        "meshy": {"api_key": ""},
        "hunyuan3d_local": {"base_url": "http://127.0.0.1:8081"},
    },
    "engines": {"godot_path": "", "blender_path": "", "cocos_creator_path": "", "unity_path": "", "unreal_path": "",
                "browser_path": "", "node_path": "",
                # Engine source trees are used as offline API references for the engineers.
                # Optional; see source_dir() for the environment fallbacks.
                "godot_source": "", "cocos_source": ""},
    "concurrency": {"tasks": 2, "llm": 4, "image": 2, "model3d": 2, "blender": 1, "engine": 1},
    "agent": {"max_steps": 24, "max_fix_rounds": 2, "max_replans": 1, "context_budget": 160000,
              "max_parallel_tools": 4, "llm_compaction": True, "max_context_retries": 3},
    "creation": {"engine": "web", "dimension": "2d", "mode": "auto", "quality": "high", "project_directory": ""},
    "appearance": {"theme": "light", "reduce_motion": False},
    "memory": {"enabled": True, "items": []},
}


class MemoryItem(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str = Field(min_length=1, max_length=80)
    text: str = Field(min_length=1, max_length=500)
    enabled: bool = True


class MemorySettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    items: list[MemoryItem] = Field(default_factory=list, max_length=50)

    @field_validator("items")
    @classmethod
    def unique_items(cls, value):
        if len({item.id for item in value}) != len(value) or len({item.text.casefold() for item in value}) != len(value):
            raise ValueError("不能添加重复的记忆")
        return value


class CreationSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    engine: Literal["web", "godot", "cocos", "unity", "unreal"] = "web"
    dimension: Literal["2d", "3d"] = "2d"
    mode: Literal["auto", "team", "expert"] = "auto"
    quality: Quality = "high"
    project_directory: str = Field("", max_length=2000)

    @field_validator("project_directory")
    @classmethod
    def directory(cls, value):
        value = value.strip().strip('"').strip()
        if value and (not Path(value).expanduser().is_absolute() or any(ord(c) < 32 for c in value)):
            raise ValueError("默认项目目录必须是绝对路径，留空使用应用管理的位置")
        return value


class AppearanceSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    theme: Literal["light", "dark", "system"] = "light"
    reduce_motion: bool = False


def validate_settings(data: dict) -> dict:
    def shape(value, default, path=""):
        if not isinstance(value, dict):
            raise ValueError(f"{path} 必须是对象")
        for key, item in value.items():
            label = f"{path}.{key}".strip(".")
            if key not in default:
                raise ValueError(f"未知设置：{label}")
            expected = default[key]
            if isinstance(expected, dict):
                shape(item, expected, label)
            elif isinstance(expected, list):
                if not isinstance(item, list):
                    raise ValueError(f"{label} 必须是列表")
            elif isinstance(expected, bool):
                if type(item) is not bool:
                    raise ValueError(f"{label} 必须是布尔值")
            elif isinstance(expected, (int, float)):
                if type(item) not in (int, float) or (isinstance(expected, int) and type(item) is not int):
                    raise ValueError(f"{label} 必须是有效数字")
            elif not isinstance(item, str):
                raise ValueError(f"{label} 必须是文本")
    shape(data, DEFAULTS)
    for section, model in (("memory", MemorySettings), ("creation", CreationSettings), ("appearance", AppearanceSettings)):
        data[section] = model.model_validate(data[section]).model_dump()
    for key, value in data["concurrency"].items():
        if not 1 <= value <= 16:
            raise ValueError(f"并发数 {key} 必须在 1–16 之间")
    for section, key, low, high in (("agent", "max_steps", 1, 100), ("agent", "max_fix_rounds", 0, 5),
                                    ("agent", "max_replans", 0, 3),
                                    ("agent", "context_budget", 16000, 2000000), ("agent", "max_parallel_tools", 1, 16),
                                    ("agent", "max_context_retries", 0, 5),
                                    ("llm", "max_retries", 0, 8), ("llm", "max_stream_retries", 0, 5),
                                    ("llm", "temperature", 0, 2), ("llm", "max_tokens", 256, 131072)):
        if not low <= data[section][key] <= high:
            raise ValueError(f"{section}.{key} 必须在 {low}–{high} 之间")
    if not data["llm"]["model"].strip():
        raise ValueError("请填写大模型名称")
    for group in ("role_models", "task_models"):
        for role, model in data["llm"][group].items():
            if len(model) > 200 or any(ord(c) < 32 for c in model):
                raise ValueError(f"llm.{group}.{role} 须为不超过 200 字的模型名称")
            data["llm"][group][role] = model.strip()
    # Windows Explorer's “copy as path” adds quotes; these are not part of the path.
    for key, value in data["engines"].items():
        data["engines"][key] = value.strip().strip('"').strip()
    from urllib.parse import urlparse
    for section in (data["llm"], *[v for v in data["image"].values() if isinstance(v, dict)],
                    *[v for v in data["model3d"].values() if isinstance(v, dict)]):
        url = section.get("base_url", "")
        if url and (urlparse(url).scheme not in {"http", "https"} or not urlparse(url).hostname):
            raise ValueError("服务地址须为完整的 http:// 或 https:// URL")
    if data["image"]["default"] not in {"dashscope", "openai", "comfyui"} or data["model3d"]["default"] not in {"parametric", "tripo", "meshy", "hunyuan3d_local"}:
        raise ValueError("未知的生成服务商")
    return data


def home() -> Path:
    root = Path(os.environ.get("RUOJING_HOME") or Path(__file__).resolve().parents[2] / "storage")
    root.mkdir(parents=True, exist_ok=True)
    return root


def _merge(base: dict, patch: dict, keep_masked: bool) -> dict:
    out = copy.deepcopy(base)
    # Credentials belong to the endpoint where the user supplied them. Enforce
    # this here, not just in the settings form (imports and direct API writes too).
    if keep_masked and "base_url" in patch and "api_key" in base:
        old_url = str(base.get("base_url", "")).strip().rstrip("/")
        new_url = str(patch["base_url"]).strip().rstrip("/")
        if old_url != new_url:
            out["api_key"] = ""
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value, keep_masked)
        elif keep_masked and key in SECRET_KEYS and value == MASK:
            continue
        else:
            out[key] = value
    return out


def _mask(data: dict) -> dict:
    return {k: _mask(v) if isinstance(v, dict) else (MASK if v else "") if k in SECRET_KEYS else v
            for k, v in data.items()}


class Settings:
    def __init__(self, path: Path | None = None):
        self.path = path or home() / "settings.json"
        self._lock = threading.Lock()
        stored = json.loads(self.path.read_text("utf-8")) if self.path.is_file() else {}
        self._data = _merge(DEFAULTS, stored, keep_masked=False)

    def get(self, dotted: str, default=None):
        node = self._data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def section(self, name: str) -> dict:
        return copy.deepcopy(self._data.get(name, {}))

    def masked(self) -> dict:
        # Lists (including memory entries) must not expose mutable settings state.
        return copy.deepcopy(_mask(self._data))

    def update(self, patch: dict) -> dict:
        with self._lock:
            data = validate_settings(_merge(self._data, patch, keep_masked=True))
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
            os.replace(tmp, self.path)
            self._data = data
        return self.masked()


def source_dir(settings: "Settings", key: str, env: str) -> Path | None:
    """Explicit setting, then env var; None when neither names an existing directory."""
    for value in (settings.get(key, ""), os.environ.get(env, "")):
        value = (value or "").strip().strip('"').strip()
        if value and Path(value).expanduser().is_dir():
            return Path(value).expanduser()
    return None


def find_executable(configured: str, env: str, names: list[str], candidates: list[str] = ()) -> str | None:
    """Explicit setting, then env var, then PATH, then well-known install locations."""
    for value in (configured, os.environ.get(env, "")):
        if value and Path(value).is_file():
            return str(Path(value))
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    for candidate in candidates:
        path = Path(candidate)
        matches = sorted(Path(path.anchor).glob(str(path.relative_to(path.anchor))), reverse=True) \
            if "*" in candidate else [path]
        for match in matches:
            if match.is_file():
                return str(match)
    return None

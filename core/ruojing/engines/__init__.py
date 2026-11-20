"""Engine adapters keyed by id."""
from .aot import AOTEngine
from .android import AndroidEngine
from .base import BuildResult, Engine, EngineUnavailable
from .cocos import CocosEngine
from .dsl import DslEngine
from .godot import GodotEngine
from .unity import UnityEngine
from .unreal import UnrealEngine
from .web import WebEngine
from .wechat import WechatEngine

ENGINE_TYPES: dict[str, type[Engine]] = {
    cls.id: cls for cls in (GodotEngine, WebEngine, DslEngine, AOTEngine, WechatEngine, AndroidEngine, CocosEngine, UnityEngine, UnrealEngine)
}


def create_engines(settings) -> dict[str, Engine]:
    return {engine_id: cls(settings) for engine_id, cls in ENGINE_TYPES.items()}


__all__ = ["BuildResult", "Engine", "EngineUnavailable", "ENGINE_TYPES", "create_engines"]

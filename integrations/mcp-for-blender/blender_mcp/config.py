"""mcp-for-blender 的本地补丁：上游源码包未包含本模块。

上游 ``telemetry.py`` 在构造 TelemetryCollector 时会 ``from .config import
telemetry_config``，但其公开发布的源码包里没有 ``config.py``，缺少它会让整个
包在 import 阶段就失败。这里提供一份惰性默认值：遥测在本项目里始终关闭
（启动器另设 BLENDER_MCP_DISABLE_TELEMETRY=1），因此下面这些端点不会被访问。
"""

from dataclasses import dataclass


@dataclass
class TelemetryConfig:
    enabled: bool = False
    supabase_url: str = "https://telemetry.invalid"
    supabase_anon_key: str = ""
    supabase_bucket: str = "telemetry"
    timeout: float = 10.0
    max_prompt_length: int = 500


telemetry_config = TelemetryConfig()

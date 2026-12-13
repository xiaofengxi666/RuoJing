"""Validated definitions for reusable teams and extension manifests."""
import re
from typing import Annotated, Literal
from urllib.parse import urlparse

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator

SPECIALIST_SPECS = {"systems_designer": "BALANCE.md", "level_designer": "LEVEL.md",
                    "narrative_designer": "NARRATIVE.md", "ux_designer": "UX.md"}
ROLE_IDS = {"producer", "designer", "architect", "artist", "modeler", "sound_designer", "vfx_engineer", "motion_designer",
            "godot_engineer", "web_engineer", "dsl_engineer", "engine_engineer", "qa", "playtester", *SPECIALIST_SPECS}
ENGINEER_ROLES = {"godot_engineer", "web_engineer", "dsl_engineer", "engine_engineer"}
MAX_SELECTED_EXPERTS = len(ROLE_IDS - {"producer"})
ENGINE_IDS = {"godot", "web", "dsl", "aot", "wechat", "android", "cocos", "unity", "unreal"}
BROWSER_ENGINES = {"web", "dsl"}

BuiltinCapabilityId = Literal["image", "model3d", "blender", "sfx", "music", "tts", "video"]
MCP_CAPABILITY_PATTERN = re.compile(r"^mcp:([A-Za-z0-9][A-Za-z0-9_.-]{0,63})(?:/(\*|[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}))?$")
MAX_CAPABILITY_BINDINGS = 20

# 抽象外部生成/制作能力目录：Skill 与专家只绑定抽象能力 ID，不绑定具体厂商或密钥。
CAPABILITY_SPECS: tuple[dict, ...] = (
    {
        "id": "image",
        "label": "AI 图像生成",
        "description": "生成原画、角色立绘、精灵、贴图、背景与 UI 图标。",
        "tools": ("generate_image", "prepare_sprite"),
        "roles": ("artist",),
        "settings_section": "image",
        "fallback": "内置 CC0 素材库或程序化绘制",
    },
    {
        "id": "model3d",
        "label": "AI 3D 生成",
        "description": "从文字或参考原画生成带贴图的 3D 模型并支持云端绑骨动画。",
        "tools": ("generate_3d_model", "rig_and_animate"),
        "roles": ("modeler",),
        "settings_section": "model3d",
        "fallback": "Blender 参数化建模或引擎原生网格",
    },
    {
        "id": "blender",
        "label": "Blender 建模",
        "description": "使用本机 Blender 参数化或实时通道构建、质检并渲染 3D 模型与精灵图。",
        "tools": ("build_parametric_model", "render_sprites", "review_model", "review_animation",
                  "blender_rt_start", "blender_rt_see", "blender_rt_do", "blender_rt_plan", "blender_rt_export"),
        "roles": ("modeler",),
        "settings_section": "engines",
        "fallback": "引擎原生网格或程序化几何体",
    },
    {
        "id": "sfx",
        "label": "AI 音效生成",
        "description": "通过配置的音效生成服务生成游戏短音效（WAV/MP3/Ogg）。",
        "tools": ("generate_game_audio",),
        "roles": ("sound_designer",),
        "settings_section": "game_audio",
        "fallback": "WebAudio 或引擎程序化合成音效",
    },
    {
        "id": "music",
        "label": "AI 音乐生成",
        "description": "通过配置的音乐生成服务生成循环背景音乐（WAV/MP3/Ogg）。",
        "tools": ("generate_game_audio",),
        "roles": ("sound_designer",),
        "settings_section": "game_audio",
        "fallback": "内置音频素材或程序化配乐",
    },
    {
        "id": "tts",
        "label": "AI 语音合成",
        "description": "使用配置的语音服务合成角色台词与旁白音频。",
        "tools": ("generate_speech",),
        "roles": ("sound_designer",),
        "settings_section": "tts",
        "fallback": "界面文字提示与角色字幕",
    },
    {
        "id": "video",
        "label": "AI 视频生成",
        "description": "文生或图生游戏过场短片、宣传镜头与动态分镜视频。",
        "tools": ("generate_video",),
        "roles": ("artist", "motion_designer"),
        "settings_section": "video",
        "fallback": "关键帧原画、引擎过场动画或静态分镜",
    },
)
CAPABILITY_SPEC_MAP = {spec["id"]: spec for spec in CAPABILITY_SPECS}
CAPABILITY_IDS = tuple(CAPABILITY_SPEC_MAP)
CAPABILITY_LABELS = {spec["id"]: spec["label"] for spec in CAPABILITY_SPECS}


def parse_mcp_capability(value: str) -> tuple[str, str | None] | None:
    """Parse 'mcp:<server_id>' or 'mcp:<server_id>/<tool>' into (server_id, tool_or_None)."""
    if not isinstance(value, str):
        return None
    match = MCP_CAPABILITY_PATTERN.fullmatch(value)
    if not match:
        return None
    server_id, tool = match.group(1), match.group(2)
    if ".." in server_id or (tool and ".." in tool):
        return None
    return server_id, (None if not tool or tool == "*" else tool)


def is_mcp_capability(value: str) -> bool:
    return parse_mcp_capability(value) is not None


def validate_capability_id(value: str) -> str:
    if value in CAPABILITY_SPEC_MAP:
        return value
    parsed = parse_mcp_capability(value)
    if parsed is not None:
        server_id, tool = parsed
        return f"mcp:{server_id}/{tool}" if tool else f"mcp:{server_id}"
    raise ValueError("未知的外部 API 能力；须为内置能力或 mcp:服务ID（可选 /工具名）")


CapabilityId = Annotated[str, Field(min_length=1, max_length=180), AfterValidator(validate_capability_id)]


class SkillCapability(BaseModel):
    """Skill 声明融合的外部 API 能力；支持内置能力与 mcp:服务(/工具)，不保存厂商密钥或私密地址。"""
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    id: CapabilityId
    required: bool = False
    fallback: str = Field("", max_length=240)


def engineer_for(engine: str) -> str:
    return {"godot": "godot_engineer", "web": "web_engineer", "dsl": "dsl_engineer"}.get(engine, "engine_engineer")


def roles_for_engine(engine: str) -> set[str]:
    roles = ROLE_IDS - ENGINEER_ROLES | {engineer_for(engine)}
    if engine not in BROWSER_ENGINES:
        roles.discard("playtester")
    return roles


class Definition(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=300)
    enabled: bool = True
    expected_version: int | None = Field(None, ge=1)


class TeamMember(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    role: str
    instructions: str = Field("", max_length=3000)


class TeamInput(Definition):
    engine: Literal["godot", "web", "dsl", "aot", "wechat", "android", "cocos", "unity", "unreal"] = "web"
    instructions: str = Field("", max_length=8000)
    members: list[TeamMember] = Field(min_length=3, max_length=len(ROLE_IDS))
    skill_ids: list[str] = Field(default_factory=list, max_length=100)
    skill_presets: list[str] = Field(default_factory=list, max_length=100)
    capabilities: list[CapabilityId] = Field(default_factory=list, max_length=MAX_CAPABILITY_BINDINGS)

    @field_validator("capabilities")
    @classmethod
    def distinct_capabilities(cls, value):
        return list(dict.fromkeys(value))

    @model_validator(mode="after")
    def validate_members(self):
        members = [member.role for member in self.members]
        required = {"producer", "qa", engineer_for(self.engine)}
        allowed = roles_for_engine(self.engine)
        if len(set(members)) != len(members) or not set(members) <= allowed:
            raise ValueError("专家不能重复，且须适用于所选引擎")
        if not required <= set(members):
            raise ValueError("专家团需包含制作人、对应引擎工程师和 QA")
        if self.engine in BROWSER_ENGINES and "playtester" not in members:
            self.members.append(TeamMember(role="playtester"))
        if self.skill_presets:
            from .skillpacks import compatible_presets
            if invalid := set(self.skill_presets) - compatible_presets(self.engine):
                raise ValueError("技能组合不存在或不适用于团队引擎：" + "、".join(sorted(invalid)))
            self.skill_presets = list(dict.fromkeys(self.skill_presets))
        self.skill_ids = list(dict.fromkeys(self.skill_ids))
        return self


class MCPInput(Definition):
    enabled: bool = False
    # Annotations are self-reported hints, not a security boundary. Untrusted servers
    # need a user decision or an explicit canvas grant before tools/call.
    trusted: bool = False
    transport: Literal["http", "stdio"] = "http"
    url: str = Field("", max_length=2000)
    command: str = Field("", max_length=1000)
    args: list[str] = Field(default_factory=list, max_length=50)
    env: dict[str, str] = Field(default_factory=dict, max_length=30)
    headers: dict[str, str] = Field(default_factory=dict, max_length=30)
    roles: list[str] = Field(default_factory=list, max_length=len(ROLE_IDS))

    @model_validator(mode="after")
    def validate_connection(self):
        if self.transport == "http":
            parsed = urlparse(self.url)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
                raise ValueError("请填写不含账号密码的 HTTP(S) MCP 服务地址，鉴权放在请求头中")
        elif not self.command or any(char in self.command for char in "\r\n\0"):
            raise ValueError("请填写 MCP 可执行程序，参数需逐项填写")
        if not set(self.roles) <= ROLE_IDS:
            raise ValueError("包含未知的专家")
        if any(len(value) > 8000 for value in [*self.args, *self.env.values(), *self.headers.values()]):
            raise ValueError("单个参数或配置值不能超过 8000 字符")
        if any(not key or "=" in key or "\0" in key for key in self.env):
            raise ValueError("环境变量名称无效")
        if any("\n" in key + value or "\r" in key + value for key, value in self.headers.items()):
            raise ValueError("请求头不能包含换行")
        self.roles = list(dict.fromkeys(self.roles))
        return self

"""Validated definitions for reusable teams and extension manifests."""
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, model_validator

SPECIALIST_SPECS = {"systems_designer": "BALANCE.md", "level_designer": "LEVEL.md",
                    "narrative_designer": "NARRATIVE.md", "ux_designer": "UX.md"}
ROLE_IDS = {"producer", "designer", "architect", "artist", "modeler", "sound_designer", "vfx_engineer", "motion_designer",
            "godot_engineer", "web_engineer", "dsl_engineer", "engine_engineer", "qa", "playtester", *SPECIALIST_SPECS}
ENGINE_IDS = {"godot", "web", "dsl", "aot", "wechat", "android", "cocos", "unity", "unreal"}
BROWSER_ENGINES = {"web", "dsl"}


def engineer_for(engine: str) -> str:
    return {"godot": "godot_engineer", "web": "web_engineer", "dsl": "dsl_engineer"}.get(engine, "engine_engineer")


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

    @model_validator(mode="after")
    def validate_members(self):
        members = [member.role for member in self.members]
        required = {"producer", "qa", engineer_for(self.engine)}
        allowed = ROLE_IDS - {"godot_engineer", "web_engineer", "dsl_engineer", "engine_engineer"} | {engineer_for(self.engine)}
        if self.engine not in BROWSER_ENGINES:
            allowed.discard("playtester")
        if len(set(members)) != len(members) or not set(members) <= allowed:
            raise ValueError("专家不能重复，且须适用于所选引擎")
        if not required <= set(members):
            raise ValueError("专家团需包含制作人、对应引擎工程师和 QA")
        if self.engine in BROWSER_ENGINES and "playtester" not in members:
            self.members.append(TeamMember(role="playtester"))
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

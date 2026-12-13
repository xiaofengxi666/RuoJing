"""Manifest and verified file loading shared by all shipped games."""
import re
from io import BytesIO
from pathlib import Path, PurePosixPath
from typing import Literal

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .capabilities import ENGINE_IDS
from .engines.web import MEADOW_MODULES, PRODUCTION_KIT, VENDOR_DIR
from .history import manifest_revision
from .library import SkillInput
from .payments.public_app import ProductFields
from .playtesting import CORE_AREAS, ReplayScenario, ReplayStep
from .storage import TEXT_SUFFIXES, content_revision, safe_join

MAX_TEMPLATE_BYTES = 128 * 1024 * 1024
MAX_TEMPLATE_FILES = 2000
BUNDLED_EXAMPLES = Path(__file__).with_name("examples")
BUNDLED_STARTERS = Path(__file__).with_name("game_starters")
MEADOW_TEMPLATE_ID = "tpl_00000000ead0"
MEADOW_VENDOR_FILES = frozenset("vendor/" + name for name in (
    *MEADOW_MODULES, "ruojing-movement.js", "three/three.core.js", "three/three.module.js", "three/LICENSE",
    "three/addons/loaders/GLTFLoader.js", "three/addons/utils/BufferGeometryUtils.js", "three/addons/utils/SkeletonUtils.js"))
SHARED_STARTER_FILES = frozenset({
    *("vendor/" + name for name in PRODUCTION_KIT),
    "vendor/ruojing-starters/game.js", "vendor/ruojing-starters/game.css",
    "vendor/ruojing-starters/scene.js", "vendor/ruojing-starters/story.js",
    "vendor/three/three.core.js", "vendor/three/three.module.js", "vendor/three/LICENSE",
})
COVER_FILE = "cover.webp"
STRATEGY_FILE = "playtests/strategies.json"


class Customization(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    label: str = Field(min_length=1, max_length=40)
    description: str = Field(default="", max_length=200)
    default_value: str = Field(default="", max_length=300)


class TemplateFields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=1000)
    instructions: str = Field(default="", max_length=4000)
    tags: list[str] = Field(default_factory=list, max_length=6)
    customizations: list[Customization] = Field(default_factory=list, max_length=8)

    @field_validator("tags")
    @classmethod
    def clean_tags(cls, values):
        tags = list(dict.fromkeys(value.strip() for value in values if value.strip()))
        if any(len(value) > 24 for value in tags):
            raise ValueError("每个标签最多 24 个字符")
        return tags

    @model_validator(mode="after")
    def unique_customizations(self):
        if len({item.key for item in self.customizations}) != len(self.customizations):
            raise ValueError("改造项标识不能重复")
        return self


class TemplateFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    size: int = Field(ge=0, le=MAX_TEMPLATE_BYTES)


class TemplateSkill(SkillInput):
    source_id: str
    source_version: int = Field(ge=1)


class TemplateOrigin(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["project", "builtin"] = "project"
    project_id: str
    project_name: str
    version_id: str
    run_id: str | None
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    accepted: bool = True

    @model_validator(mode="after")
    def check_acceptance_source(self):
        expected = self.kind == "project"
        if self.accepted != expected:
            raise ValueError("模板来源类型与验收状态不符")
        return self


class TemplateRecord(TemplateFields):
    schema_version: Literal[1] = 1
    id: str = Field(pattern=r"^tpl_[a-f0-9]{12}$")
    created_at: str
    engine: str
    dimension: Literal["2d", "3d"]
    source: TemplateOrigin
    files: dict[str, TemplateFile] = Field(min_length=1, max_length=MAX_TEMPLATE_FILES)
    skills: list[TemplateSkill] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def check_files(self):
        if self.engine not in ENGINE_IDS:
            raise ValueError("模板使用了未知引擎")
        for name in self.files:
            parts = PurePosixPath(name).parts
            if not parts or name.startswith("/") or "\\" in name or any(part in {".", ".."} or ":" in part for part in parts):
                raise ValueError("模板文件路径无效")
        if sum(item.size for item in self.files.values()) > MAX_TEMPLATE_BYTES:
            raise ValueError("模板资源总量不能超过 128 MiB")
        if manifest_revision({name: item.model_dump() for name, item in self.files.items()}) != self.source.revision:
            raise ValueError("模板工程清单与来源版本不一致")
        return self


class ExampleFields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    summary: str = Field(min_length=1, max_length=120)
    accent: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    icon: str = Field(min_length=1, max_length=8)
    product: ProductFields


class LocalizedTemplate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=1000)
    controls: str = Field(min_length=1, max_length=600)


class BundledTemplate(TemplateRecord):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    entry: str
    cover: TemplateFile
    controls: str = Field(min_length=1, max_length=600)
    translations: dict[Literal["en"], LocalizedTemplate]
    playtests: dict[Literal["desktop", "mobile", "native"], TemplateFile]
    example: ExampleFields | None = None

    @model_validator(mode="after")
    def check_bundled(self):
        if self.source.kind != "builtin" or self.source.run_id is not None:
            raise ValueError("发行模板不能携带用户验收记录")
        if self.entry not in self.files or (self.engine == "web" and self.entry != "index.html"):
            raise ValueError("发行模板入口无效")
        if self.example is None and not re.fullmatch(r"tpl_[a-f0-9]{12}", self.id):
            raise ValueError("内置模板标识无效")
        if self.example is not None and self.engine != "web":
            raise ValueError("试玩示例必须是 Web 工程")
        if self.translations.keys() != {"en"}:
            raise ValueError("发行模板必须提供英文元数据")
        devices = {"desktop", "mobile"} if self.engine == "web" else {"native"}
        if self.playtests.keys() != devices:
            raise ValueError("发行模板缺少相应设备的基线")
        return self


class TemplateStrategies(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1]
    weak: list[ReplayStep] = Field(min_length=1, max_length=48)
    idle: list[ReplayStep] = Field(min_length=1, max_length=12)

    @model_validator(mode="after")
    def validate_strategies(self):
        if any(step.action not in {"click", "inspect", "wait"} or step.hold
               or step.action == "click" and not step.selector for step in self.weak):
            raise ValueError("弱操作路线使用可见选择器，桌面点击与手机触控共用")
        if all(step.action != "click" for step in self.weak):
            raise ValueError("弱操作路线至少包含一次低收益操作")
        if any(step.action not in {"wait", "inspect"} or step.hold for step in self.idle):
            raise ValueError("挂机路线开始后仅允许等待与观察")
        if all(step.action != "wait" or step.duration_ms < 1000 for step in self.idle):
            raise ValueError("挂机路线须包含至少一秒的无输入观察")
        for steps in (self.weak, self.idle):
            if not any(step.expect and step.expect.area == "ending" for step in steps):
                raise ValueError("策略路线须断言参与方式对应的玩法结果")
        return self


def read_bundled_manifest(directory: Path, *, example: bool) -> BundledTemplate:
    path = safe_join(directory.parent, f"{directory.name}/template.json")
    record = BundledTemplate.model_validate_json(path.read_bytes())
    if record.id != directory.name or (record.example is not None) != example:
        raise ValueError(f"{directory.name} 的发行模板标识或类型无效")
    return record


def verify_template_file(path: Path, entry: TemplateFile, *, checkout=False) -> bytes:
    size = path.stat().st_size
    restore_eol = (checkout and (path.suffix.lower() in TEXT_SUFFIXES or path.name in {".gitignore", "LICENSE"})
                   and entry.size // 2 <= size <= entry.size * 2)
    if size != entry.size and not restore_eol:
        raise ValueError(f"模板文件大小已改变：{path.name}")
    data = path.read_bytes()
    if len(data) != entry.size and restore_eol:
        # Restore the bytes covered by the manifest if Git changed checkout line endings.
        data = data.replace(b"\r\n", b"\n")
        if len(data) < entry.size:
            data = data.replace(b"\n", b"\r\n")
    if len(data) != entry.size or content_revision(data) != entry.hash:
        raise ValueError(f"模板文件校验失败：{path.name}")
    return data


def is_bundled_vendor(identity: str, name: str) -> bool:
    return name in SHARED_STARTER_FILES or (identity == MEADOW_TEMPLATE_ID and name in MEADOW_VENDOR_FILES)


def read_bundled_file(directory: Path, name: str, entry: TemplateFile) -> bytes:
    local = safe_join(directory, "game/" + name)
    if is_bundled_vendor(directory.name, name) and not local.is_file():
        path = safe_join(VENDOR_DIR, name.removeprefix("vendor/"))
    else:
        path = local
    return verify_template_file(path, entry, checkout=True)


def bundled_cover(directory: Path, record: BundledTemplate) -> bytes:
    data = verify_template_file(safe_join(directory, COVER_FILE), record.cover)
    with Image.open(BytesIO(data)) as image:
        width, height = image.size
        if image.format != "WEBP" or width < 960 or height < 540 or width * 9 != height * 16:
            raise ValueError("发行模板封面必须为至少 960×540 的 16:9 WebP")
        image.load()
    return data


def bundled_scenarios(directory: Path, record: BundledTemplate) -> list[ReplayScenario]:
    if record.engine != "web":
        return []
    scenarios = []
    for device, entry in record.playtests.items():
        path = safe_join(directory, f"playtests/{device}.json")
        scenario = ReplayScenario.model_validate_json(verify_template_file(path, entry, checkout=True))
        size = (1440, 900) if device == "desktop" else (390, 844)
        actual_size = (scenario.width or size[0], scenario.height or size[1])
        inputs = {"click", "key"} if device == "desktop" else {"touch"}
        if (scenario.device != device or scenario.entry != record.entry or scenario.visual_setup or scenario.standalone
                or actual_size != size or not any(step.action in inputs for step in scenario.steps)):
            raise ValueError(f"无效的模板试玩设备或操作：{record.id}/{device}")
        areas = {step.expect.area for step in scenario.steps if step.expect and step.expect.operator != "unchanged"}
        if not CORE_AREAS <= areas:
            raise ValueError(f"模板试玩缺少断言：{record.id}/{device} {sorted(CORE_AREAS - areas)}")
        scenarios.append(scenario)
    if strategy_file := record.files.get(STRATEGY_FILE):
        strategies = TemplateStrategies.model_validate_json(read_bundled_file(directory, STRATEGY_FILE, strategy_file))
        for baseline in tuple(scenarios):
            start = baseline.steps[0]
            if not start.expect or start.expect.area != "start" or start.action not in {"click", "touch", "key"}:
                raise ValueError(f"策略路线需共用原版进入玩法步骤：{record.id}/{baseline.device}")
            for label, steps in (("弱操作", strategies.weak), ("挂机", strategies.idle)):
                interaction = "touch" if baseline.device == "mobile" else "click"
                steps = [step.model_copy(update={"action": interaction}) if step.action == "click" else step for step in steps]
                scenarios.append(ReplayScenario(name=f"{record.name} · {label}", device=baseline.device,
                                                seed=baseline.seed, steps=[start, *steps]))
    return scenarios

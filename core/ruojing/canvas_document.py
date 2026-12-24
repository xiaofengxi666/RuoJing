"""Canvas document schema, node validation and stable JSON representation."""
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .canvas_dsl import DslBinding
from .canvas_tuning import TuningBinding
from .canvas_rules import refresh_rule
from .canvas_runtime import AnimationData, FieldRef, InputData, rule_actions
from .canvas_media import (
    GENERATION_TYPES, AudioGenerationData, GenerationData, ImageGenerationData, VideoGenerationData, ModelGenerationData,
)
from .pixel_effects import EffectOptions
from .effect_composition import CUSTOM_EFFECT_ID, EffectComposition, EffectDraft
from .page_layout import ComponentNodeData, PageNodeData

NodeType = Literal["game", "params", "entity", "level", "rule", "note", "text", "image", "video", "model3d", "effect", "blockout",
                   "component", "page", "audio", "playtest", "input", "animation"]
ID = r"^[A-Za-z0-9_-]{1,48}$"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Binding(Strict):
    file: str = Field(min_length=1, max_length=300)
    anchor: str = Field(min_length=1, max_length=200)


class Item(Strict):
    """数值表的一行；value 的类型由 kind 决定。"""
    id: str = Field(pattern=ID)
    key: str = Field(default="", max_length=60)
    label: str = Field(min_length=1, max_length=60)
    kind: Literal["number", "boolean", "text"] = "number"
    value: bool | float | str
    unit: str = Field(default="", max_length=12)
    min: float | None = None
    max: float | None = None
    step: float | None = Field(default=None, gt=0)
    binding: Binding | DslBinding | TuningBinding | None = None
    hint: str = Field(default="", max_length=200)
    runtime: bool | None = None
    persist: bool = False

    @model_validator(mode="after")
    def _value_matches_kind(self):
        if self.persist and not self.runtime:
            raise ValueError("存档字段必须是局内状态")
        if isinstance(self.binding, DslBinding) and self.kind != "number":
            raise ValueError("DSL 属性只支持数值项")
        if isinstance(self.binding, TuningBinding) and self.kind != "number":
            raise ValueError("玩法参数只支持数值项")
        if self.kind == "number" and (isinstance(self.value, bool) or not isinstance(self.value, (int, float))):
            raise ValueError("数值项的值必须是数字")
        if self.kind == "boolean" and not isinstance(self.value, bool):
            raise ValueError("开关项的值必须是 true / false")
        if self.kind == "text":
            if not isinstance(self.value, str) or len(self.value) > 500:
                raise ValueError("文本项的值必须是不超过 500 字的文字")
        return self


class PlaytestData(Strict):
    baseline_id: str | None = Field(default=None, pattern=ID)


class GameData(Strict):
    summary: str = Field(default="", max_length=2000)
    goal: str = Field(default="", max_length=1000)
    save_on: Literal["manual", "change", "checkpoint"] | None = None


class ParamsData(Strict):
    items: list[Item] = Field(default_factory=list, max_length=60)


class DescribedData(Strict):
    description: str = Field(default="", max_length=1500)
    items: list[Item] = Field(default_factory=list, max_length=60)


class MapLocation(Strict):
    x: float = Field(ge=0, le=100)
    y: float = Field(ge=0, le=100)
    quest_id: str | None = Field(default=None, pattern=ID)
    map_id: str | None = Field(default=None, pattern=ID)


class MapStamp(Strict):
    kind: Literal['tree', 'pine', 'flower', 'lamp', 'well', 'boat', 'crate', 'hazard']
    x: int = Field(ge=0)
    y: int = Field(ge=0)


class MapLabel(Strict):
    # 地名标注（码头、后厨等）：落在某一格，每格至多一个。
    text: str = Field(min_length=1, max_length=12)
    x: int = Field(ge=0)
    y: int = Field(ge=0)


class TileMap(Strict):
    cols: int = Field(ge=8, le=48)
    rows: int = Field(ge=8, le=32)
    tiles: str = Field(pattern=r'^[gwrxfd]+$', max_length=1536)
    elevations: str | None = Field(default=None, pattern=r'^[0-4]+$', max_length=1536)
    stamps: list[MapStamp] = Field(default_factory=list, max_length=400)
    # 后加字段：旧地图没有地名；为空时保存不落盘，旧画布内容不变。
    labels: list[MapLabel] = Field(default_factory=list, max_length=60)

    @model_validator(mode='after')
    def _cells(self):
        if len(self.tiles) != self.cols * self.rows:
            raise ValueError('图块数量与地图尺寸不符')
        if self.elevations is not None and len(self.elevations) != len(self.tiles):
            raise ValueError('地形高度数量与地图尺寸不符')
        seen: set[tuple[int, int]] = set()
        for stamp in self.stamps:
            if stamp.x >= self.cols or stamp.y >= self.rows:
                raise ValueError('地图图标超出范围')
            if (stamp.x, stamp.y) in seen:
                raise ValueError('地图图标位置重复')
            seen.add((stamp.x, stamp.y))
        named: set[tuple[int, int]] = set()
        for label in self.labels:
            if label.x >= self.cols or label.y >= self.rows:
                raise ValueError('地名标注超出范围')
            if (label.x, label.y) in named:
                raise ValueError('地名标注位置重复')
            named.add((label.x, label.y))
        return self


class LevelData(DescribedData):
    location: MapLocation | None = None
    tilemap: TileMap | None = None


class CharacterRelation(Strict):
    target: str = Field(pattern=ID)
    label: str = Field(min_length=1, max_length=40)


class CharacterCard(Strict):
    # 定位与性格是后加字段：旧画布缺省为配角、空性格，读写都兼容。
    role: Literal['protagonist', 'deuteragonist', 'supporting', 'mentor', 'ally', 'antagonist', 'npc', 'faction'] = 'supporting'
    identity: str = Field(default='', max_length=240)
    personality: str = Field(default='', max_length=240)
    motivation: str = Field(default='', max_length=600)
    portrait: str | None = Field(default=None, pattern=ID)
    relations: list[CharacterRelation] = Field(default_factory=list, max_length=100)


class EntityData(DescribedData):
    character: CharacterCard | None = None


class Reference(Strict):
    node_id: str = Field(pattern=ID)
    item_id: str | None = Field(default=None, pattern=ID)


class RuleEvent(Strict):
    kind: Literal['custom', 'start', 'collision', 'timer', 'input'] = 'custom'
    subject: str = Field(default='', max_length=100)
    subject_ref: Reference | None = None
    input_ref: FieldRef | None = None
    detail: str = Field(default='', max_length=400)


class RuleCondition(Strict):
    id: str = Field(pattern=ID)
    field: str = Field(max_length=100)
    field_ref: Reference | None = None
    operator: Literal['==', '!=', '>', '>=', '<', '<='] = '=='
    value: str = Field(default='', max_length=200)


class RuleAction(Strict):
    id: str = Field(pattern=ID)
    kind: Literal['custom', 'set', 'add', 'spawn', 'destroy', 'notify', 'chain'] = 'custom'
    rule_id: str | None = Field(None, pattern=ID)
    delay_ms: int = Field(0, ge=0, le=60000)
    target: str = Field(default='', max_length=100)
    target_ref: Reference | None = None
    value: str = Field(default='', max_length=400)


class RuleStructure(Strict):
    event: RuleEvent
    match: Literal['all', 'any'] = 'all'
    conditions: list[RuleCondition] = Field(default_factory=list, max_length=20)
    actions: list[RuleAction] = Field(default_factory=list, max_length=20)
    else_actions: list[RuleAction] = Field(default_factory=list, max_length=20)

    @model_validator(mode='after')
    def _unique_ids(self):
        for items in (self.conditions, self.actions + self.else_actions):
            if len({item.id for item in items}) != len(items):
                raise ValueError('条件或动作 id 重复')
        return self


class QuestDesign(Strict):
    lane: Literal['main', 'side', 'hidden'] = 'main'
    next: list[str] = Field(default_factory=list, max_length=100)
    # 制作进度只由作者标记，AI 修改不会改动它。
    status: Literal['draft', 'writing', 'implemented'] = 'draft'

    @model_validator(mode='after')
    def _targets(self):
        if len(set(self.next)) != len(self.next) or any(not re.fullmatch(ID, key) for key in self.next):
            raise ValueError('后续任务标识无效或重复')
        return self


class RecipeAmount(Strict):
    name: str = Field(min_length=1, max_length=60)
    quantity: int = Field(strict=True, ge=1, le=1_000_000)


class CraftRecipe(Strict):
    ingredients: list[RecipeAmount] = Field(min_length=1, max_length=60)
    product: RecipeAmount


class RuleData(Strict):
    recipe: CraftRecipe | None = None
    quest: QuestDesign | None = None
    when: str = Field(default="", max_length=600)
    then: str = Field(default="", max_length=1200)
    enabled: bool = True
    structure: RuleStructure | None = None


class NoteData(Strict):
    text: str = Field(default="", max_length=3000)


class EffectRecipe(Strict):
    effect_id: str = Field(default='impacts/hit-spark', pattern=r'^[a-z-]+/[a-z-]+$', max_length=80)
    options: EffectOptions = Field(default_factory=EffectOptions)
    composition: EffectComposition | None = None

    @model_validator(mode='after')
    def _composition_matches_id(self):
        if (self.effect_id == CUSTOM_EFFECT_ID) != (self.composition is not None):
            raise ValueError('自制特效必须附带可编辑工程，预设特效不接收自制工程')
        return self


class EffectWorkbenchSettings(Strict):
    background: Literal['dark', 'light', 'checker'] = 'dark'
    mode: Literal['library', 'ai', 'manual'] | None = None


class EffectData(EffectRecipe):
    description: str = Field(default='', max_length=1500)
    prompt: str = Field(default='', max_length=2000)
    ai_draft: EffectDraft | None = None
    asset_id: str | None = Field(default=None, pattern=r'^[A-Za-z0-9_-]{1,120}$')
    rendered: EffectRecipe | None = None
    workbench: EffectWorkbenchSettings = Field(default_factory=EffectWorkbenchSettings)


Vec3 = tuple[float, float, float]


class BlockoutSlot(Strict):
    """白膜场景里的一个灰盒：带语义标签的世界包围盒（米，Y 轴向上）。"""
    id: str = Field(pattern=ID)
    label: str = Field(min_length=1, max_length=60)
    tag: str = Field(default="", max_length=40)
    role: Literal["scenery", "player", "goal", "hazard", "interactive"] = "scenery"
    check_id: str | None = Field(None, pattern=r"^[a-z][a-z0-9_]{0,39}$")
    bbox: tuple[Vec3, Vec3]
    anchor: Literal["floor", "wall", "ceiling", "free"] = "floor"
    rotationY: float = Field(default=0, ge=-7, le=7)
    replacedWith: str | None = Field(default=None, pattern=r"^[a-z0-9-]{1,48}$")
    # Blender 对齐后导出的替换模型，指向项目资产；为空时前端按包围盒即时预览。
    fittedAssetId: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,120}$")

    @model_validator(mode="after")
    def _ordered(self):
        lo, hi = self.bbox
        if any(hi[i] < lo[i] for i in range(3)) or any(abs(v) > 1e4 for v in (*lo, *hi)):
            raise ValueError("灰盒包围盒无效")
        return self


class BlockoutScene(Strict):
    version: Literal[1] = 1
    name: str = Field(default="", max_length=60)
    slots: list[BlockoutSlot] = Field(default_factory=list, max_length=120)

    @model_validator(mode="after")
    def unique_slots(self):
        if len({slot.id for slot in self.slots}) != len(self.slots):
            raise ValueError("白膜槽位 ID 重复")
        return self


class BlockoutData(Strict):
    prompt: str = Field(default="", max_length=2000)
    scene: BlockoutScene | None = None
    library: str = Field(default="/asset-library/catalog.json", max_length=200)
    selected_slot: str | None = Field(default=None, pattern=ID)


DATA_MODELS: dict[str, type[BaseModel]] = {
    "game": GameData, "params": ParamsData, "entity": EntityData, "level": LevelData, "rule": RuleData, "note": NoteData,
    "text": GenerationData, "image": ImageGenerationData, "video": VideoGenerationData, "model3d": ModelGenerationData,
    "effect": EffectData, "blockout": BlockoutData, "component": ComponentNodeData, "page": PageNodeData,
    "audio": AudioGenerationData, "playtest": PlaytestData,
    "input": InputData, "animation": AnimationData,
}


def _data(type_: str, data: Any) -> dict:
    value = DATA_MODELS[type_].model_validate(data).model_dump()
    for item in value.get("items", []):
        if item["runtime"] is None:
            item.pop("runtime")
        if not item["persist"]:
            item.pop("persist")
    if type_ == "game" and value["save_on"] is None:
        value.pop("save_on")
    if type_ == "animation":
        for state in value["states"]:
            if not state["motion_clip_index"]:
                state.pop("motion_clip_index")
    if type_ in GENERATION_TYPES and value.get("result_input") and value["result_input"].get("audio_kind") is None:
        value["result_input"].pop("audio_kind", None)
    if type_ in GENERATION_TYPES and value.get("result_input") and not value["result_input"].get("reference_url"):
        value["result_input"].pop("reference_url", None)
    if type_ == 'rule':
        for key in ('quest', 'recipe'):
            if value[key] is None:
                value.pop(key)
    if type_ == 'entity' and value['character'] is None:
        value.pop('character')
    if type_ == 'level':
        for key in ('location', 'tilemap'):
            if value[key] is None:
                value.pop(key)
        if value.get('location') and value['location']['map_id'] is None:
            value['location'].pop('map_id')
        if value.get('tilemap') is not None and not value['tilemap']['labels']:
            value['tilemap'].pop('labels')
        if value.get('tilemap') is not None and not (value['tilemap']['elevations'] or '').strip('0'):
            value['tilemap'].pop('elevations')
    if type_ == 'effect':
        # Preserve the shape of existing preset nodes and snapshots.
        for key in ('composition', 'ai_draft', 'prompt'):
            if not value.get(key):
                value.pop(key, None)
        if value.get('rendered') and value['rendered'].get('composition') is None:
            value['rendered'].pop('composition', None)
        if value['workbench'].get('mode') is None:
            value['workbench'].pop('mode', None)
    if type_ == 'rule' and value.get('structure'):
        s = value['structure']
        if not s['else_actions']:
            s.pop('else_actions')
        if not s['event']['input_ref']:
            s['event'].pop('input_ref')
        for a in rule_actions(s):
            if not a['delay_ms']:
                a.pop('delay_ms')
            if not a['rule_id']:
                a.pop('rule_id')
        for part, key in [(s['event'], 'subject_ref'), *((c, 'field_ref') for c in s['conditions']), *((a, 'target_ref') for a in rule_actions(s))]:
            if part.get(key) is None:
                part.pop(key, None)
            elif part[key].get('item_id') is None:
                part[key].pop('item_id', None)
    if type_ == 'rule' and value.get('structure') is None:
        value.pop('structure', None)
    return value


class Exec(Strict):
    """节点的执行意图；只有显式填写时才影响编译出的任务。"""
    role: str | None = Field(default=None, max_length=40)
    skill_ids: list[str] = Field(default_factory=list, max_length=100)
    model: str | None = Field(default=None, max_length=200)
    tools: list[str] = Field(default_factory=list, max_length=30)
    group: str | None = Field(default=None, max_length=60)
    retries: int = Field(default=0, ge=0, le=3)
    approval: bool = False
    review_after: bool = False
    max_stage_tokens: int = Field(0, strict=True, ge=0, le=100_000_000)


class AnnotationFrame(Strict):
    width: float = Field(ge=240, le=4000)
    height: float = Field(ge=140, le=4000)
    color: Literal['amber', 'blue', 'green', 'purple'] = 'amber'


class Node(Strict):
    id: str = Field(pattern=ID)
    type: NodeType
    name: str = Field(min_length=1, max_length=40)
    x: float = Field(ge=-1e6, le=1e6)
    y: float = Field(ge=-1e6, le=1e6)
    collapsed: bool = False
    data: dict
    # 上次与游戏同步时的 data；为空表示新节点，尚未进入游戏。
    synced: dict | None = None
    # 谁来做、带哪些技能与工具、是否单独成组；为空时沿用项目默认。
    exec: Exec | None = None
    source_key: str | None = Field(default=None, max_length=300)
    layout_group: str | None = Field(default=None, max_length=60)
    group_collapsed: bool = False
    frame: AnnotationFrame | None = None
    evidence: 'NodeEvidence | None' = None

    @model_validator(mode="after")
    def _typed(self):
        self.data = _data(self.type, self.data)
        if self.frame and self.type != 'note':
            raise ValueError('只有便签可以作为注释框')
        items = self.data.get('items', [])
        if len({i['id'] for i in items}) != len(items):
            raise ValueError('同一节点内的属性 id 重复')
        if self.synced is not None:
            self.synced = _data(self.type, self.synced)
        return self


class NodeEvidence(Strict):
    run_id: str = Field(pattern=r'^[A-Za-z0-9_-]{1,120}$')
    task_ids: list[str] = Field(default_factory=list, max_length=400)


Node.model_rebuild()


class RoutePoint(Strict):
    x: float = Field(ge=-1e6, le=1e6)
    y: float = Field(ge=-1e6, le=1e6)


class Edge(Strict):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    id: str = Field(pattern=ID)
    source: str = Field(alias="from", pattern=ID)
    target: str = Field(alias="to", pattern=ID)
    kind: Literal['legacy', 'influence', 'dependency'] = 'legacy'
    points: list[RoutePoint] = Field(default_factory=list, max_length=12)


class Viewport(Strict):
    x: float = Field(ge=-1e7, le=1e7)
    y: float = Field(ge=-1e7, le=1e7)
    zoom: float = Field(gt=0, le=10)


class Removed(Strict):
    id: str | None = Field(default=None, pattern=ID)
    type: NodeType
    name: str = Field(min_length=1, max_length=40)
    summary: str = Field(default="", max_length=600)


class CanvasDoc(Strict):
    version: Literal[1] = 1
    game_source_revision: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    nodes: list[Node] = Field(default_factory=list, max_length=400)
    edges: list[Edge] = Field(default_factory=list, max_length=1200)
    viewport: Viewport | None = None
    removed: list[Removed] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def _consistent(self):
        ids = [n.id for n in self.nodes]
        if len(set(ids)) != len(ids):
            raise ValueError("节点 id 重复")
        if len({e.id for e in self.edges}) != len(self.edges):
            raise ValueError('连线 id 重复')
        known = set(ids)
        self.edges = [e for e in self.edges if e.source in known and e.target in known and e.source != e.target]
        types = {n.id: n.type for n in self.nodes}
        tested = set()
        animated = set()
        for edge in self.edges:
            source, target = types[edge.source], types[edge.target]
            if target == 'playtest':
                if source != 'game' or edge.kind == 'dependency' or edge.target in tested:
                    raise ValueError('每个试玩验收节点只能接收一个游戏的验收连线')
                tested.add(edge.target)
            if source == 'playtest':
                raise ValueError('试玩验收节点没有输出端口')
            if target == 'audio' and source != 'text':
                raise ValueError('音频生成接收文本节点的输出')
            if target == 'animation' and edge.kind != 'dependency':
                if source not in {'image', 'model3d'} or edge.target in animated:
                    raise ValueError('动画只接收一个模型或精灵图')
                animated.add(edge.target)
            if target == 'input' and edge.kind != 'dependency':
                raise ValueError('输入映射节点没有玩法输入端口')
        nodes = [n.model_dump() for n in self.nodes]
        for node in self.nodes:
            if node.type == 'rule':
                refresh_rule(node.data, nodes)
        return self


def dump(doc: CanvasDoc) -> dict:
    value = doc.model_dump(by_alias=True)
    if value['game_source_revision'] is None:
        value.pop('game_source_revision')
    for edge in value['edges']:
        if not edge['points']:
            edge.pop('points')
    for node in value['nodes']:
        if node['frame'] is None:
            node.pop('frame')
    return value

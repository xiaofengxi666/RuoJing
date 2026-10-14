"""游戏规则画布：把一个游戏表示成由数值表、规则、角色、关卡等节点组成的工作流。

画布文档存在项目目录的 canvas.json（不进入游戏工程，也不随游戏导出）。
- 数值项可以带 binding（文件 + 源码锚点），修改后由 /apply 直接改写源码里的字面量，无需等待 AI；
- 规则、描述等文字类改动交给专家（前端发起运行）；
- /extract 让模型读游戏源码生成节点，失败时退回到确定性的常量扫描；
- /assist 让模型只修改用户选中的节点，返回建议，由用户在画布上采纳。
"""
import asyncio
import json
import re
import threading
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .llm import LLMError, parse_json
from .storage import FileConflictError, PathError, _write_json, content_revision

router = APIRouter(prefix="/api/projects/{pid}/canvas", tags=["canvas"])
_lock = threading.Lock()

NodeType = Literal["game", "params", "entity", "level", "rule", "note"]
ID = r"^[A-Za-z0-9_-]{1,48}$"
DOC_LIMIT = 1_000_000
# 读给模型的源码总量；超出部分只列文件名。
SOURCE_BUDGET = 60_000
CODE_SUFFIXES = {".js", ".mjs", ".ts", ".html", ".json", ".gd", ".cs", ".cpp", ".h", ".py", ".lua", ".cfg", ".ini", ".yaml", ".yml", ".csv"}
NUMBER = re.compile(r"-?\d+(?:\.\d+)?")
BOOLEAN = re.compile(r"\b(?:true|false|True|False)\b")


# ---- 文档模型 -------------------------------------------------------------------------------------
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
    binding: Binding | None = None
    hint: str = Field(default="", max_length=200)

    @model_validator(mode="after")
    def _value_matches_kind(self):
        if self.kind == "number" and (isinstance(self.value, bool) or not isinstance(self.value, (int, float))):
            raise ValueError("数值项的值必须是数字")
        if self.kind == "boolean" and not isinstance(self.value, bool):
            raise ValueError("开关项的值必须是 true / false")
        if self.kind == "text":
            if not isinstance(self.value, str) or len(self.value) > 500:
                raise ValueError("文本项的值必须是不超过 500 字的文字")
        return self


class GameData(Strict):
    summary: str = Field(default="", max_length=2000)
    goal: str = Field(default="", max_length=1000)


class ParamsData(Strict):
    items: list[Item] = Field(default_factory=list, max_length=60)


class DescribedData(Strict):
    description: str = Field(default="", max_length=1500)
    items: list[Item] = Field(default_factory=list, max_length=60)


class RuleData(Strict):
    when: str = Field(default="", max_length=600)
    then: str = Field(default="", max_length=1200)
    enabled: bool = True


class NoteData(Strict):
    text: str = Field(default="", max_length=3000)


DATA_MODELS: dict[str, type[Strict]] = {
    "game": GameData, "params": ParamsData, "entity": DescribedData, "level": DescribedData, "rule": RuleData, "note": NoteData,
}


def _data(type_: str, data: Any) -> dict:
    return DATA_MODELS[type_].model_validate(data).model_dump()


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

    @model_validator(mode="after")
    def _typed(self):
        self.data = _data(self.type, self.data)
        if self.synced is not None:
            self.synced = _data(self.type, self.synced)
        return self


class Edge(Strict):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    id: str = Field(pattern=ID)
    source: str = Field(alias="from", pattern=ID)
    target: str = Field(alias="to", pattern=ID)


class Viewport(Strict):
    x: float = Field(ge=-1e7, le=1e7)
    y: float = Field(ge=-1e7, le=1e7)
    zoom: float = Field(gt=0, le=10)


class Removed(Strict):
    type: NodeType
    name: str = Field(min_length=1, max_length=40)
    summary: str = Field(default="", max_length=600)


class CanvasDoc(Strict):
    version: Literal[1] = 1
    nodes: list[Node] = Field(default_factory=list, max_length=400)
    edges: list[Edge] = Field(default_factory=list, max_length=1200)
    viewport: Viewport | None = None
    removed: list[Removed] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def _consistent(self):
        ids = [n.id for n in self.nodes]
        if len(set(ids)) != len(ids):
            raise ValueError("节点 id 重复")
        known = set(ids)
        self.edges = [e for e in self.edges if e.source in known and e.target in known and e.source != e.target]
        return self


def dump(doc: CanvasDoc) -> dict:
    return doc.model_dump(by_alias=True)


# ---- 存储 -----------------------------------------------------------------------------------------
def _storage(request: Request, pid: str):
    storage = request.app.state.services.storage
    try:
        storage.get_project(pid)
    except KeyError:
        raise HTTPException(404, "项目不存在") from None
    return storage


def _canvas_path(storage, pid: str):
    return storage.project_dir(pid) / "canvas.json"


def _read(storage, pid: str) -> tuple[dict | None, str | None]:
    path = _canvas_path(storage, pid)
    if not path.is_file():
        return None, None
    data = path.read_bytes()
    try:
        return dump(CanvasDoc.model_validate(json.loads(data))), content_revision(data)
    except (ValueError, ValidationError):
        # 文件损坏时不覆盖，让用户从游戏重新读取或手动处理。
        raise HTTPException(500, "画布文件已损坏，请删除项目目录下的 canvas.json 后重新从游戏读取") from None


@router.get("")
def get_canvas(request: Request, pid: str):
    doc, revision = _read(_storage(request, pid), pid)
    return {"doc": doc, "revision": revision}


class SaveIn(Strict):
    doc: CanvasDoc
    expected_revision: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


@router.put("")
def save_canvas(request: Request, pid: str, body: SaveIn):
    storage = _storage(request, pid)
    payload = dump(body.doc)
    encoded = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    if len(encoded) > DOC_LIMIT:
        raise HTTPException(413, "画布内容过大，请删减节点后再保存")
    with _lock:
        path = _canvas_path(storage, pid)
        current = content_revision(path.read_bytes()) if path.is_file() else None
        if current != body.expected_revision:
            raise HTTPException(409, "画布已在其他窗口修改，请重新加载后再编辑")
        _write_json(path, payload)
    return {"revision": content_revision(encoded)}


# ---- 源码锚点 -------------------------------------------------------------------------------------
def anchor_pattern(anchor: str) -> re.Pattern:
    """锚点两端若是标识符字符，要求边界，避免 speed: 420 命中 maxspeed: 4200。"""
    head = r"(?<![\w$])" if re.match(r"[\w$]", anchor) else ""
    tail = r"(?![\w.])" if re.search(r"[\w$]$", anchor) else ""
    return re.compile(head + re.escape(anchor) + tail)


def literal_of(anchor: str, kind: str) -> re.Match | None:
    """锚点中最后一个对应类型的字面量（数字或布尔），也就是要被改写的那一个。"""
    matches = list((NUMBER if kind == "number" else BOOLEAN).finditer(anchor))
    return matches[-1] if matches else None


def format_value(value: bool | float, kind: str, original: str) -> str:
    if kind == "boolean":
        word = "true" if value else "false"
        return word.capitalize() if original[:1].isupper() else word
    number = float(value)
    if number.is_integer() and "." not in original:
        return str(int(number))
    return f"{number:.6f}".rstrip("0").rstrip(".") if not number.is_integer() else f"{number:.1f}"


def replace_in_anchor(anchor: str, kind: str, value: bool | float) -> str:
    match = literal_of(anchor, kind)
    if not match:
        raise ValueError("锚点里没有可改写的值")
    return anchor[:match.start()] + format_value(value, kind, match.group()) + anchor[match.end():]


def check_binding(text: str, binding: dict, kind: str) -> bool:
    anchor = binding.get("anchor", "")
    return kind in {"number", "boolean"} and literal_of(anchor, kind) is not None \
        and len(anchor_pattern(anchor).findall(text)) == 1


class ChangeIn(Strict):
    # 前端用「节点 id.数值 id」标识一项改动，只用于对应返回结果。
    id: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,100}$")
    file: str = Field(min_length=1, max_length=300)
    anchor: str = Field(min_length=1, max_length=200)
    kind: Literal["number", "boolean"]
    value: bool | float

    @model_validator(mode="after")
    def _value(self):
        if (self.kind == "boolean") != isinstance(self.value, bool):
            raise ValueError("值与类型不符")
        return self


class ApplyIn(Strict):
    changes: list[ChangeIn] = Field(min_length=1, max_length=200)
    label: str = Field(default="画布数值同步", max_length=120)


@router.post("/apply")
def apply_values(request: Request, pid: str, body: ApplyIn):
    """按锚点改写源码中的字面量。每个文件一次比较交换写入；锚点失效的项返回错误交给 AI 处理。"""
    svc = request.app.state.services
    storage = _storage(request, pid)
    results: list[dict] = []
    by_file: dict[str, list[ChangeIn]] = {}
    for change in body.changes:
        by_file.setdefault(change.file, []).append(change)
    written: list[str] = []
    for file, changes in by_file.items():
        try:
            text, revision = storage.read_game_file_snapshot(pid, file, limit=2_000_000)
        except (FileNotFoundError, PathError):
            results += [{"id": c.id, "ok": False, "error": f"找不到文件 {file}"} for c in changes]
            continue
        updated, outcome = text, []
        for change in changes:
            pattern = anchor_pattern(change.anchor)
            found = pattern.findall(updated)
            if len(found) != 1:
                outcome.append({"id": change.id, "ok": False,
                                "error": "源码中找不到该数值" if not found else "源码中该数值出现了多处，无法确定位置"})
                continue
            try:
                anchor = replace_in_anchor(change.anchor, change.kind, change.value)
            except ValueError as e:
                outcome.append({"id": change.id, "ok": False, "error": str(e)})
                continue
            updated = pattern.sub(lambda _: anchor, updated, count=1)
            outcome.append({"id": change.id, "ok": True, "anchor": anchor})
        if updated != text:
            try:
                storage.write_game_file(pid, file, updated, expected_revision=revision)
                written.append(file)
            except FileConflictError:
                outcome = [{"id": o["id"], "ok": False, "error": "文件正被其他人修改，请稍后重试"} for o in outcome]
        results += outcome
    version_id = None
    if written:
        project = storage.update_project(pid)
        svc.bus.publish("project.updated", pid, {"project": project})
        for file in written:
            svc.bus.publish("file.updated", pid, {"path": file})
        try:
            version_id = storage.history.capture(pid, kind="canvas", label=body.label)["id"]
        except Exception:  # noqa: BLE001 — 版本记录失败不影响已写入的数值
            version_id = None
    return {"results": results, "files": written, "version_id": version_id}


# ---- 读取游戏 -------------------------------------------------------------------------------------
def _sources(storage, pid: str) -> list[tuple[str, str]]:
    """主游戏的源码，小文件优先；跳过试玩副本与依赖目录。"""
    files = []
    for name in storage.list_game_files(pid):
        lower = name.lower()
        if not any(lower.endswith(s) for s in CODE_SUFFIXES):
            continue
        if lower.startswith(("trial/", "node_modules/", "dist/", "build/", "library/")) or lower.endswith((".min.js", "package-lock.json")):
            continue
        try:
            text, _ = storage.read_game_file_snapshot(pid, name, limit=SOURCE_BUDGET)
        except (FileNotFoundError, PathError):
            continue
        files.append((name, text))
    files.sort(key=lambda f: (0 if "/src/" in "/" + f[0] or f[0].startswith("src/") else 1, len(f[1])))
    return files


CONST = re.compile(r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Z][A-Z0-9_]{1,40})\s*=\s*(-?\d+(?:\.\d+)?|true|false)\b", re.M)
GD_CONST = re.compile(r"^\s*(?:const|@export\s+var|var)\s+([A-Za-z_][A-Za-z0-9_]{1,40})\s*(?::\s*\w+)?\s*:?=\s*(-?\d+(?:\.\d+)?|true|false)\b", re.M)
SKIP_CONSTS = {"TRIAL"}


def scan_constants(sources: list[tuple[str, str]]) -> list[dict]:
    """不依赖模型：把源码顶层的大写常量整理成每个文件一个数值表。"""
    nodes = []
    for name, text in sources:
        pattern = GD_CONST if name.endswith(".gd") else CONST if name.endswith((".js", ".mjs", ".ts")) else None
        if not pattern:
            continue
        items = []
        for match in pattern.finditer(text):
            key, raw = match.group(1), match.group(2)
            if key in SKIP_CONSTS:
                continue
            anchor = match.group(0).strip()
            kind = "boolean" if raw in {"true", "false"} else "number"
            if not check_binding(text, {"anchor": anchor}, kind):
                continue
            value: bool | float = raw == "true" if kind == "boolean" else float(raw)
            items.append({"id": f"i{len(items)}", "key": key, "label": key.replace("_", " ").title(), "kind": kind, "value": value,
                          "binding": {"file": name, "anchor": anchor}})
        if items:
            nodes.append({"type": "params", "name": name.rsplit("/", 1)[-1][:40], "data": {"items": items[:60]}})
    return nodes


EXTRACT_PROMPT = """你是游戏策划，正在把一个已有游戏整理成“规则画布”。阅读下面的源码，输出 JSON（不要输出其他文字）：
{{"nodes": [节点...], "edges": [[来源节点序号, 目标节点序号], ...]}}
节点格式：{{"type": 类型, "name": "不超过 12 字的名称", "data": {{...}}}}，类型与 data：
- "game"：整体玩法，data = {{"summary": "核心玩法", "goal": "胜负条件"}}，恰好一个，放在第一个；
- "params"：全局数值表，data = {{"items": [数值项...]}}；
- "entity"：角色 / 敌人 / 道具，data = {{"description": "说明", "items": [数值项...]}}；
- "level"：关卡或难度曲线，data = {{"description": "说明", "items": [数值项...]}}；
- "rule"：一条玩法规则，data = {{"when": "触发条件", "then": "结果"}}。
数值项：{{"key": "源码中的名字", "label": "中文名", "kind": "number" 或 "boolean" 或 "text", "value": 当前值, "unit": "单位，可空",
"min": 合理下限, "max": 合理上限, "step": 步长, "binding": {{"file": "文件路径", "anchor": "源码原文片段"}} 或 null}}
binding.anchor 必须逐字复制源码里包含该值的一小段（例如 "speed: 420" 或 "const START_LIVES = 3"），并且在该文件中只出现一次，
值必须是片段里最后一个数字 / 布尔；找不到唯一片段就写 null。只提取影响玩法与手感的数值（速度、血量、时间、数量、分数、概率等），
忽略 UI 坐标、颜色和技术常量。edges 表示依赖：角色、关卡、数值表连到相关规则，所有节点最终连到 game 节点。
节点总数不超过 16 个。

游戏：{name}（{engine}）
描述：{description}

{sources}"""


def _source_block(sources: list[tuple[str, str]]) -> str:
    parts, used = [], 0
    for name, text in sources:
        if used + len(text) > SOURCE_BUDGET:
            parts.append(f"### {name}\n（文件过大，已省略）")
            continue
        parts.append(f"### {name}\n```\n{text}\n```")
        used += len(text)
    return "\n\n".join(parts)[: SOURCE_BUDGET + 4000]


def clean_nodes(raw_nodes: Any, texts: dict[str, str], limit: int = 24) -> list[dict]:
    """把模型输出整理成合法节点：未知字段丢弃、绑定逐个验证，坏节点跳过。"""
    nodes = []
    for index, raw in enumerate(raw_nodes if isinstance(raw_nodes, list) else []):
        if not isinstance(raw, dict) or raw.get("type") not in DATA_MODELS or raw.get("type") == "note":
            continue
        type_ = raw["type"]
        data = raw.get("data") if isinstance(raw.get("data"), dict) else {}
        fields = DATA_MODELS[type_].model_fields
        data = {k: v for k, v in data.items() if k in fields}
        if "items" in data:
            data["items"] = _clean_items(data["items"], texts)
        for key in ("summary", "goal", "description", "when", "then"):
            if key in data:
                data[key] = str(data[key] or "")[: fields[key].metadata[0].max_length if fields[key].metadata else 600]
        try:
            data = _data(type_, data)
        except ValidationError:
            continue
        name = str(raw.get("name") or type_).strip()[:40] or type_
        nodes.append({"index": index, "type": type_, "name": name, "data": data, "id": raw.get("id")})
        if len(nodes) >= limit:
            break
    return nodes


def _clean_items(raw_items: Any, texts: dict[str, str]) -> list[dict]:
    items = []
    for raw in raw_items if isinstance(raw_items, list) else []:
        if not isinstance(raw, dict):
            continue
        kind = raw.get("kind") if raw.get("kind") in {"number", "boolean", "text"} else "number"
        value = raw.get("value")
        if kind == "number" and isinstance(value, str):
            try:
                value = float(value)
            except ValueError:
                kind = "text"
        if kind == "boolean" and isinstance(value, str):
            value = value.strip().lower() == "true"
        if kind == "number" and (isinstance(value, bool) or not isinstance(value, (int, float))):
            continue
        binding = raw.get("binding") if isinstance(raw.get("binding"), dict) else None
        if binding:
            file, anchor = str(binding.get("file") or ""), str(binding.get("anchor") or "")
            binding = {"file": file, "anchor": anchor} if file in texts and 0 < len(anchor) <= 200 \
                and check_binding(texts[file], {"anchor": anchor}, kind) else None
        if binding and kind == "number":
            # 以源码里的真实值为准，模型抄错的值不能写回去。
            value = float(literal_of(binding["anchor"], "number").group())
        label = str(raw.get("label") or raw.get("key") or "").strip()[:60]
        if not label:
            continue
        item = {"id": str(raw.get("id") or f"i{len(items)}")[:48], "key": str(raw.get("key") or "")[:60], "label": label,
                "kind": kind, "value": value if kind != "text" else str(value or "")[:500], "unit": str(raw.get("unit") or "")[:12],
                "binding": binding, "hint": str(raw.get("hint") or "")[:200]}
        if not re.fullmatch(ID, item["id"]):
            item["id"] = f"i{len(items)}"
        for bound in ("min", "max", "step"):
            if isinstance(raw.get(bound), (int, float)) and not isinstance(raw.get(bound), bool):
                item[bound] = float(raw[bound])
        if item.get("step") is not None and item["step"] <= 0:
            item.pop("step")
        try:
            items.append(Item.model_validate(item).model_dump())
        except ValidationError:
            continue
        if len(items) >= 60:
            break
    return items


def _edges(raw_edges: Any, nodes: list[dict]) -> list[list[int]]:
    position = {node["index"]: i for i, node in enumerate(nodes)}
    edges = []
    for pair in raw_edges if isinstance(raw_edges, list) else []:
        if isinstance(pair, list) and len(pair) == 2 and all(isinstance(x, int) for x in pair):
            a, b = position.get(pair[0]), position.get(pair[1])
            if a is not None and b is not None and a != b and [a, b] not in edges:
                edges.append([a, b])
    return edges[:200]


def _with_game_node(project: dict, nodes: list[dict], edges: list[list[int]]) -> tuple[list[dict], list[list[int]]]:
    if not any(n["type"] == "game" for n in nodes):
        nodes = [{"type": "game", "name": project["name"][:40], "data": _data("game", {"summary": project.get("description", "")[:2000]})},
                 *nodes]
        edges = [[a + 1, b + 1] for a, b in edges]
    game = next(i for i, n in enumerate(nodes) if n["type"] == "game")
    linked = {a for a, _ in edges}
    edges += [[i, game] for i in range(len(nodes)) if i != game and i not in linked]
    return [{"type": n["type"], "name": n["name"], "data": n["data"]} for n in nodes], edges


async def _ask(svc, prompt: str) -> dict:
    async with svc.lanes.use("llm"):
        reply = await asyncio.wait_for(svc.model.chat([{"role": "user", "content": prompt}],
                                                      model=svc.model_name("designer")), timeout=180)
    return parse_json(reply.content)


@router.post("/extract")
async def extract(request: Request, pid: str):
    svc = request.app.state.services
    storage = _storage(request, pid)
    project = storage.get_project(pid)
    sources = _sources(storage, pid)
    if not sources:
        raise HTTPException(400, "游戏工程里还没有源码，请先让专家制作游戏")
    texts = dict(sources)
    warning = ""
    try:
        reply = await _ask(svc, EXTRACT_PROMPT.format(name=project["name"], engine=project["engine"],
                                                      description=project.get("description", "")[:800],
                                                      sources=_source_block(sources)))
        nodes = clean_nodes(reply.get("nodes"), texts)
        edges = _edges(reply.get("edges"), nodes)
        if not any(n["type"] != "game" for n in nodes):
            raise ValueError("empty")
        source = "ai"
    except (LLMError, ValueError, TimeoutError, KeyError, TypeError) as e:
        nodes, edges, source = [dict(n, index=i) for i, n in enumerate(scan_constants(sources))], [], "scan"
        warning = (str(e) if isinstance(e, LLMError) and "API Key" in str(e) else "AI 解析失败") + "，已改为扫描源码常量"
        if not nodes:
            raise HTTPException(422, warning.replace("已改为扫描源码常量", "源码中也没有找到可调的常量")) from None
    nodes, edges = _with_game_node(project, nodes, edges)
    return {"nodes": nodes, "edges": edges, "source": source, "warning": warning}


# ---- AI 修改选中节点 ------------------------------------------------------------------------------
ASSIST_PROMPT = """你是资深游戏数值与玩法策划。用户在规则画布上选中了一些节点，请按要求修改它们。
要求：{instruction}

游戏：{name}（{engine}）{description}
画布中其他节点（只读参考）：
{context}

选中的节点（JSON）：
{selected}

输出 JSON（不要输出其他文字）：
{{"summary": "一两句话说明改了什么、为什么",
 "changes": [{{"id": "节点 id", "name": "可选的新名称", "data": 修改后的完整 data}}],
 "new_nodes": [{{"type": "rule|params|entity|level", "name": "名称", "data": {{...}}}}]}}
规则：只能修改选中的节点，data 结构与输入保持一致；数值项保留原 id、key、kind 与 binding，只调整 value（以及必要的 min/max）；
可以修改规则文字、描述，可以新增数值项（新项不写 binding）；确有必要时才新增节点，最多 3 个；未改动的节点不要出现在 changes 中。"""


class AssistIn(Strict):
    instruction: str = Field(min_length=1, max_length=1000)
    nodes: list[Node] = Field(min_length=1, max_length=30)
    context: str = Field(default="", max_length=6000)


@router.post("/assist")
async def assist(request: Request, pid: str, body: AssistIn):
    svc = request.app.state.services
    storage = _storage(request, pid)
    project = storage.get_project(pid)
    selected = [{"id": n.id, "type": n.type, "name": n.name, "data": n.data} for n in body.nodes if n.type != "note"]
    if not selected:
        raise HTTPException(400, "便签不能交给 AI 修改，请选择规则、数值或角色节点")
    prompt = ASSIST_PROMPT.format(instruction=body.instruction, name=project["name"], engine=project["engine"],
                                  description=("\n描述：" + project["description"][:600]) if project.get("description") else "",
                                  context=body.context or "（无）", selected=json.dumps(selected, ensure_ascii=False)[:24_000])
    try:
        reply = await _ask(svc, prompt)
    except LLMError as e:
        raise HTTPException(502, f"AI 暂时无法给出建议：{e}") from None
    except (TimeoutError, asyncio.TimeoutError):
        raise HTTPException(504, "AI 响应超时，请稍后重试") from None
    original = {n.id: n for n in body.nodes}
    # 绑定只认原节点里已有的：模型不能凭空把数值指向别处的源码。
    bindings = {(n.id, i["id"]): i.get("binding") for n in body.nodes for i in n.data.get("items", [])}
    changes = []
    for raw in reply.get("changes") if isinstance(reply.get("changes"), list) else []:
        node = original.get(raw.get("id")) if isinstance(raw, dict) else None
        if not node or node.type == "note":
            continue
        cleaned = clean_nodes([{"type": node.type, "name": raw.get("name") or node.name, "data": raw.get("data")}], {})
        if not cleaned:
            continue
        data = cleaned[0]["data"]
        for item in data.get("items", []):
            item["binding"] = bindings.get((node.id, item["id"]))
        if data != node.data or cleaned[0]["name"] != node.name:
            changes.append({"id": node.id, "name": cleaned[0]["name"], "data": data})
    new_nodes = [{"type": n["type"], "name": n["name"], "data": n["data"]}
                 for n in clean_nodes(reply.get("new_nodes"), {}, limit=3) if n["type"] != "game"]
    if not changes and not new_nodes:
        raise HTTPException(422, "AI 没有给出有效的修改，换个说法再试试")
    return {"summary": str(reply.get("summary") or "")[:600], "changes": changes, "new_nodes": new_nodes}

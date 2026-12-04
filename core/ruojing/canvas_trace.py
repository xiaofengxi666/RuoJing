"""Resolve runtime entity types against the saved canvas and current source."""
from collections import defaultdict

from pydantic import BaseModel, ConfigDict, Field

from . import dsl_properties
from .canvas_experience import Revision
from .canvas_source import anchor_location
from .engines.dsl import DslEngine
from .storage import FileConflictError, PathError


class TraceModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class SourceLocation(TraceModel):
    file: str
    line: int = Field(ge=1)
    column: int = Field(ge=1)
    symbol: str


class EntityTraceEntry(TraceModel):
    entity_type: str
    node_ids: list[str]
    sources: list[SourceLocation]


class CanvasEntityMap(TraceModel):
    source_revision: Revision
    engine: str
    entities: list[EntityTraceEntry]
    by_node: dict[str, list[str]]


def _declared_node_type(node, engine):
    source = (node.get("source_key") or "").split(":", 3)
    if engine == "dsl" and source[:2] == ["dsl", "owner"] and len(source) == 4:
        return source[2]
    if engine == "web" and node["type"] == "entity" and source[0] in {"code", "json"} and len(source) == 4:
        return source[3]
    return ""


def _bound_types(items):
    owners = set()
    for item in items:
        target = (item.get("binding") or {}).get("target", "")
        owner, dot, _ = target.partition(".")
        if dot and owner != "state":
            owners.add(owner)
    return owners


def _web_texts(storage, pid, nodes, file_limit):
    files = set(storage.revision_files(pid, authoring_only=True))
    texts = {}
    for node in nodes:
        if node["type"] != "entity" and not _bound_types(node["data"].get("items", [])):
            continue
        for item in node["data"].get("items", []):
            binding = item.get("binding") or {}
            if "anchor" not in binding:
                continue
            file = binding["file"].replace("\\", "/")
            if file not in files or file in texts:
                continue
            try:
                if storage.game_file_digest(pid, file)[1] <= file_limit:
                    texts[file] = storage.read_game_file(pid, file, limit=file_limit)
            except (FileNotFoundError, PathError):
                continue
    return texts


def _anchor_sources(items, texts, entity_type):
    for item in items:
        binding = item.get("binding") or {}
        if "anchor" not in binding:
            continue
        file = binding["file"].replace("\\", "/")
        if file in texts and (position := anchor_location(texts[file], binding["anchor"])):
            line, column = position
            yield SourceLocation(file=file, line=line, column=column, symbol=item.get("key") or entity_type)


async def build_entity_map(storage, pid: str, *, dsl_engine: DslEngine | None = None) -> CanvasEntityMap:
    # Canvas saves take the document lock before the storage lock.
    from .canvas_api import SOURCE_FILE_LIMIT, _lock as canvas_lock, _read as read_canvas

    with canvas_lock, storage._lock:
        engine = storage.get_project(pid)["engine"]
        doc, _ = read_canvas(storage, pid)
        revision = storage.source_revision(pid)
        nodes = doc["nodes"] if doc else []
        sources = dsl_properties.read_sources(storage, pid) if engine == "dsl" else {}
        texts = _web_texts(storage, pid, nodes, SOURCE_FILE_LIMIT) if engine == "web" else {}

    entries = {}
    aliases = defaultdict(set)
    if sources:
        result = await dsl_properties.run_source_command(dsl_engine or DslEngine({}), storage.game_dir(pid),
                                                         "entity-locations", sources)
        for raw in result["entities"]:
            location = SourceLocation.model_validate({key: value for key, value in raw.items() if key != "tags"})
            name = location.symbol
            entry = entries.setdefault(name, EntityTraceEntry(entity_type=name, node_ids=[], sources=[]))
            entry.sources.append(location)
            for tag in raw["tags"]:
                aliases[tag].add(name)
    declared = set(entries)
    by_node = {}
    # Prefer the entity card as the first jump target when a type also has parameter nodes.
    for node in sorted(nodes, key=lambda node: node["type"] != "entity"):
        items = node["data"].get("items", [])
        names = _bound_types(items)
        if name := _declared_node_type(node, engine):
            names.add(name)
        elif node["type"] == "entity" and (not names or node["name"] in declared or node["name"] in aliases):
            names.add(node["name"])
        types = sorted({name for key in names for name in (aliases.get(key, {key}) if key not in declared else {key})})
        if types:
            by_node[node["id"]] = types
        for name in types:
            entry = entries.setdefault(name, EntityTraceEntry(entity_type=name, node_ids=[], sources=[]))
            entry.node_ids.append(node["id"])
            for location in _anchor_sources(items, texts, name):
                if location not in entry.sources:
                    entry.sources.append(location)
    if storage.source_revision(pid) != revision:
        raise FileConflictError("读取实体映射期间源码已改变，请重新读取")
    return CanvasEntityMap(source_revision=revision, engine=engine,
                           entities=[entries[name] for name in sorted(entries)], by_node=by_node)


def resolve_entity_pick(entity_map: CanvasEntityMap, entity_type: str) -> list[EntityTraceEntry]:
    return [entry for entry in entity_map.entities if entry.entity_type == entity_type]


def resolve_node_entities(entity_map: CanvasEntityMap, node_id: str) -> list[str]:
    return entity_map.by_node.get(node_id, [])

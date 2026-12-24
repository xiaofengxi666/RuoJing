"""Read-only parameter suggestions for the world model's analytical scenarios."""
import asyncio
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .. import web_navigation
from ..game_tuning import TuningParameter, read_tuning
from ..storage import FileConflictError
from ..tuning_impact import Revision, analyze_sources


class WorldRulesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: Revision
    expected_canvas_revision: Revision | None


class RuleComparison(BaseModel):
    operator: Literal["<", "<=", ">", ">=", "==", "===", "!=", "!=="]
    limit: float
    reversed: bool


class RuleLocation(BaseModel):
    kind: Literal["declaration", "read"]
    path: str
    line: int = Field(ge=1)
    column: int = Field(ge=1)
    comparison: RuleComparison | None


class RuleSource(BaseModel):
    slot: Literal["lift", "gravity", "vx", "hp", "power", "armor", "interval", "delay", "stock", "cost", "uses"]
    symbol: str
    value: float
    factor: Literal[1, 1000]
    tuning: TuningParameter | None
    sites: list[RuleLocation]


class WorldRules(BaseModel):
    revision: str
    canvas_revision: str | None
    sources: list[RuleSource]
    warnings: list[str]


# A hint about a quantity, never a claim that the engine uses our formula.
_NAMES = {
    "lift": ("jump_speed", "jump_velocity", "jump_vy", "lift"),
    "gravity": ("gravity", "gravity_y", "fall_acceleration"),
    "vx": ("horizontal_speed", "run_speed", "move_speed", "velocity_x", "speed"),
    "hp": ("enemy_hp", "target_hp", "enemy_health", "monster_hp", "boss_hp"),
    "power": ("attack_damage", "base_damage", "attack_power", "damage", "bullet_damage"),
    "armor": ("enemy_armor", "armor", "defense", "defence", "flat_defense"),
    "interval": ("attack_interval_ms", "attack_interval", "fire_interval_ms", "fire_interval", "attack_cooldown_ms"),
    "delay": ("first_hit_ms", "windup_ms", "attack_windup_ms"),
    "stock": ("fuel_capacity", "initial_fuel", "starting_fuel", "initial_energy", "energy_capacity",
              "ammo_capacity", "starting_gold", "effort_limit", "scanner_capacity", "crossing_limit", "initial_stock"),
    "cost": ("sailing_cost", "move_cost", "energy_cost", "attack_cost", "ammo_cost", "fuel_cost", "action_cost",
             "unit_cost", "miss_cost", "empty_crossing_cost"),
    "uses": ("action_count", "move_count", "use_count"),
}
_SLOTS = {name: slot for slot, names in _NAMES.items() for name in names}


def _suggestion(name, symbol, value, sites, tuning=None):
    slot = _SLOTS.get(name)
    if not slot or not 0 <= value <= 1_000_000:
        return
    unit = tuning.unit.lower().replace(" ", "") if tuning else ""
    factor = 1
    if slot in {"vx", "lift", "gravity"}:
        units = {"px/s²", "px/s^2", "px/s2", "像素/秒²"} if slot == "gravity" else {"px/s", "像素/秒"}
        if (unit and unit not in units) or not value:
            return
    elif slot in {"interval", "delay"}:
        if unit in {"s", "秒"}:
            factor = 1000
        elif unit not in {"ms", "毫秒"} and (unit or not name.endswith("_ms")):
            return
        if (slot == "interval" and not value) or value * factor > 1_000_000:
            return
    elif unit in {"%", "％", "倍", "倍率", "s", "秒", "ms", "毫秒"}:
        return
    if slot == "uses" and int(value) != value:
        return
    return RuleSource(slot=slot, symbol=symbol, value=value, tuning=tuning, factor=factor, sites=sites)


def _verify(store, pid, request):
    from ..tools.canvas import freeze_canvas_snapshot

    if (store.game_revision(pid, verify_content=True) != request.expected_revision or
            (freeze_canvas_snapshot(store, pid) or {}).get("revision") != request.expected_canvas_revision):
        raise FileConflictError("工程或画布已变化，请刷新世界模型后再推演。")


async def world_rules(services, pid, request):
    store = services.storage
    if store.get_project(pid)["engine"] != "web":
        raise ValueError("从工程读取推演参数目前仅支持 Web 游戏。")
    await asyncio.to_thread(_verify, store, pid, request)
    parameters, warnings, data = [], [], {}
    try:
        tuning, _, _ = await asyncio.to_thread(read_tuning, store, pid)
        parameters = [p for p in tuning.parameters if p.id in _SLOTS]
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        warnings.append("无法核对 tuning.json，已跳过配表。")
    runtime = web_navigation._runtime(services.settings)
    if runtime:
        try:
            catalog = dict(names=list(_SLOTS), parameters=[p.id for p in parameters])
            data = await analyze_sources(runtime, store.game_dir(pid), (pid, "creator"), dict(catalog=catalog))
            if "unavailable" in data:
                raise ValueError
            warnings.extend(data["warnings"])
        except (OSError, ValueError, TimeoutError, AssertionError):
            warnings.append("无法完整分析脚本，仅列出可核对的配表。")
    else:
        warnings.append("本机缺少 Node.js 或 TypeScript，未分析脚本。")
    locations = {row["name"]: row["sites"] for row in data.get("parameters", ())}
    suggestions = [_suggestion(p.id, p.id, p.value, locations.get(p.id, []), p) for p in parameters]
    suggestions.extend(_suggestion(c["id"], c["name"], c["value"], c["sites"]) for c in data.get("constants", ()))
    await asyncio.to_thread(_verify, store, pid, request)
    return WorldRules(revision=request.expected_revision, canvas_revision=request.expected_canvas_revision,
                      sources=[s for s in suggestions if s], warnings=warnings)

"""Version-bound tuning proofs for the bundled turn-based games.

Build with scripts/build_template_tuning.mjs. Only immutable, reviewed data is
loaded here. A modified game's rules are never executed or assumed equivalent.
"""
import json
from functools import lru_cache
from pathlib import Path

from .storage import PathError, content_revision

GUIDES = Path(__file__).with_name("tuning_guides")
GLIDER = "tpl_000000001003"
WIND = "tpl_00000000100d"
ICE = "tpl_00000000100e"
SUPPORTED = frozenset({GLIDER, WIND, ICE})
COPY_DESCRIPTIONS = {
    GLIDER: "在林道间左右滑翔，保护机翼并在终点前收集足够的上升气流。",
    WIND: "在三条风渠上切换风机，引开三轮逆潮并守住屏障。",
    ICE: "预判滑行的停靠位置，在额度用尽前把信送到旗标。",
}
ICE_INSTRUCTIONS = "lake 描述固定冰面。遇岸、达到单次滑距上限或抵达旗标时会停止滑行。调整地图后用真实方向输入复核。"


@lru_cache(maxsize=len(SUPPORTED))
def load_guide(identity):
    if identity not in SUPPORTED:
        return None
    try:
        data = json.loads((GUIDES / f"{identity}.json").read_bytes())
    except (OSError, ValueError):
        return None
    return data if data["id"] == identity else None


def _bound_guide(identity, revision, document, read):
    guide = load_guide(identity)
    if not guide or guide["revision"] != revision:
        return None
    fields = {p.id: p for p in document.parameters}
    if len(fields) != len(guide["parameters"]):
        return None
    for spec in guide["parameters"]:
        field = fields.get(spec["id"])
        if field is None or any(getattr(field, k) != spec[k] for k in ("min", "max", "step")):
            return None
    for name, expected in guide["hashes"].items():
        if content_revision(read(name).replace(b"\r\n", b"\n")) != expected:
            return None
    return guide


def project_guide(store, pid, document):
    project = store.get_project(pid)
    source = project.get("template_source") or {}
    if (source.get("source_kind") != "builtin" or source.get("reference_archive")
            or project["engine"] != "web" or project["dimension"] != "2d"):
        return None

    def read(name):
        if store.game_file_digest(pid, name)[1] > 65_536:
            raise ValueError("游戏规则已改变")
        return store.read_game_bytes_snapshot(pid, name)[0]

    try:
        return _bound_guide(source["id"], source["source_revision"], document, read)
    except (KeyError, OSError, ValueError, PathError):
        return None


def template_guide(record, files):
    if record.source.kind != "builtin" or record.id not in SUPPORTED:
        return None
    from .game_tuning import parse_tuning

    document = parse_tuning(files["tuning.json"])
    return _bound_guide(record.id, record.source.revision, document, files.__getitem__)


def public_guide(guide):
    if not guide:
        return None
    # Route zero means the complete search terminated without a win.
    return dict(axes=[p["id"] for p in guide["parameters"]], presets=guide["presets"],
                weak_wins=[i for i, row in enumerate(guide["rows"]) if row and row["ending"] == "won"],
                choices=guide["choices"], routes=[row["actions"] if row else [] for row in guide["rows"]])


def solution(guide, values):
    index = 0
    for p in guide["parameters"]:
        count = round((p["max"] - p["min"]) / p["step"]) + 1
        offset = (values[p["id"]] - p["min"]) / p["step"]
        if not 0 <= offset < count or not offset.is_integer():
            raise ValueError("参数不在已验证的刻度范围内")
        index = index * count + int(offset)
    return guide["rows"][guide["choices"][index]]


def require_playable(guide, document):
    if not guide:
        return None
    values = {p.id: p.value for p in document.parameters}
    row = solution(guide, values)
    if row is None:
        raise ValueError("当前参数组合已证无解，请调整参数或恢复标准预设后再保存。")
    return row


def theme_options(record):
    if (record.source.kind == "builtin" and (guide := load_guide(record.id))
            and guide["revision"] == record.source.revision):
        result = {"live_tuning": True}
        if record.id == ICE:
            result["themes"] = [dict(id="aurora", name="极光雪原")]
        return result
    return {}


def apply_theme(guide, files, theme):
    if not guide or guide["id"] != ICE or theme != "aurora":
        raise ValueError("当前模板不支持该主题")
    files["style.css"] += b"\n" + (GUIDES / "aurora.css").read_bytes()
    files["assets/skater.svg"] = (GUIDES / "aurora.svg").read_bytes()
    files["STYLE.md"] = (b"A violet night rink with mint aurora ribbons, frosted periwinkle ice, and a gold marker. "
                         b"The courier wears a bright cream parka, coral scarf and oversized amber goggles.\n")


def tuning_handoff(guide, files, theme):
    """Describe settings already applied so a later AI edit starts from the same copy."""
    from .game_tuning import parse_tuning

    document = parse_tuning(files["tuning.json"])
    applied = [f"{p.name} {p.value:g}{p.unit}" for p in document.parameters]
    if theme:
        applied.append("极光雪原外观")
    current = "当前副本已应用" + "、".join(applied) + "。"
    if guide["id"] == ICE:
        current += ICE_INSTRUCTIONS
    return current


def apply_template_tuning(record, files, scenarios, values, guide):
    from .game_tuning import parse_tuning
    from .template_tuning_routes import tuned_scenarios

    if not guide:
        raise ValueError("该模板或目标引擎不支持直接调参，请重新打开模板")
    original = parse_tuning(files["tuning.json"])
    document = original.with_values(values)
    row = require_playable(guide, document)
    if original == document:
        return scenarios
    files["tuning.json"] = (json.dumps(document.model_dump(), ensure_ascii=False, indent=2) + "\n").encode()
    # Keep the copy's instructions true even after another edit in the project panel.
    design = files["DESIGN.md"].decode().replace(record.description, COPY_DESCRIPTIONS[record.id])
    if record.id == ICE:
        design = design.replace(record.instructions, ICE_INSTRUCTIONS)
        plan = files["PLAN.md"].decode().replace("在 14 点额度内", "在滑行额度内")
        plan = plan.replace("信使遇岸停下", "信使遇岸或达到滑距上限时停下")
        files["PLAN.md"] = plan.replace("沿东岸长滑至旗标", "沿东岸到达旗标").encode()
        contract = json.loads(files["game-design.json"])
        contract.update(signature="遇岸、滑到单次距离上限或抵达旗标时停下，在停靠点选择新的方向。",
                        climax="绕开中央岩岸，沿东岸抵达旗标。")
        for condition in contract["failure_conditions"]:
            if condition["check_id"] == "stop_at_bank":
                condition["description"] = "横向滑行未在冰岸前或单次滑距上限处停下"
        files["game-design.json"] = (json.dumps(contract, ensure_ascii=False, indent=2) + "\n").encode()
    files["DESIGN.md"] = design.encode()
    settings = {p.id: p.value for p in document.parameters}
    return tuned_scenarios(record, files, scenarios, guide, row, settings)

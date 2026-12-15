"""Compose mechanics and search for playable lessons, independently of project code."""
import json
import re
from functools import lru_cache
from itertools import combinations
from pathlib import Path
from typing import Literal

import quickjs
from pydantic import BaseModel, Field, model_validator

from .example_tuning import TuningRevision
from .game_tuning import GameTuning
from .iteration import ValidationBrief
from .storage import content_revision

ASSETS = Path(__file__).with_name("director_assets")
Family = Literal["ice", "trail", "lights", "pulse"]
FAMILIES = {"ice": "冰面滑行", "trail": "步行迷宫", "lights": "翻灯阵列", "pulse": "单键换轨"}
GOALS = {"intro": "掌握基本操作", "wait": "必须主动等待", "choice": "效率与奖励两条路线",
         "collect": "先取得印记", "combine": "取印、等待与延迟兑现", "rhythm": "掌握换轨节奏", "custom": "验证自由组合",
         "wait_choice": "等待后选择效率或奖励", "collect_choice": "取印后选择效率或奖励",
         "combine_choice": "取印、等待并权衡奖励"}
REASONS = {"idle": "不操作即可获胜", "constant": "重复单一输入即可获胜", "transfer": "照搬前关解法",
           "skip_wait": "可以绕过等待", "unsolved": "步数内无解", "choice": "缺少有效选择", "trade": "缺少收益取舍",
           "inactive": "机制未触发", "intro": "不符合入门目标", "timing": "不需要节奏变化", "undo": "回溯复验失败",
           "replay": "解法回放失败", "near": "未找到仅差一步的反例", "budget": "搜索达到上限"}


class Gene(BaseModel):
    id: str
    name: str
    description: str
    families: list[Family]
    interface: str
    state: str
    requires: list[str] = []
    excludes: list[str] = []
    parameter: str = ""
    scenario: str


def gene(key, name, description, families, interface, state, scenario, **options):
    return Gene(id=key, name=name, description=description, families=families.split(),
                interface=interface, state=state, scenario=scenario, **options)


GENES = {g.id: g for g in (
    gene("tide", "潮汐门", "只有指定回合能通过，翻灯锁还需要先等待蓄能。", "ice trail lights",
         "行动 / 等待 → 开门判定", "回合、相位", "验证门会拦截操作，教学关另禁用等待搜索", parameter="period"),
    gene("rune", "收集印记", "离开前必须经过印记。", "ice trail",
         "经过印记 → 解锁出口", "拾取回合", "未取得印记时出口拒绝通关"),
    gene("delay", "延迟收益", "拾取后还需度过若干回合才能兑现。", "ice trail",
         "印记 → 延时解锁", "拾取回合、当前回合", "提前到达与成熟后到达对照", requires=["rune"], parameter="delay"),
    gene("bonus", "奖励岔路", "收集可选星标，寻找更高收益的解法。", "ice trail lights",
         "经过或按下星标 → 奖励一次", "星标、得分", "验证星标可以实际取得并提高得分"),
    gene("fragile", "一次踏板", "经过后消失，回头时须另寻路径。", "ice trail",
         "离开 → 地形封闭", "已碎裂地块", "获胜路线必须经过碎裂格"),
    gene("rewind", "时间回溯", "可撤回一次上个有效动作，保留一次纠错机会。", "ice trail lights",
         "回溯 → 前一状态", "上一步、可用次数", "首步回溯后按原解法通关"),
    gene("diagonal", "斜向共振", "翻转中心及斜邻灯，代替十字联动。", "lights",
         "按灯 → 斜邻翻转", "九灯位图", "从目标反向构造并正向点亮"),
    gene("chain", "连续奖励", "连续命中星光或增加亮灯数时叠加收益。", "lights pulse",
         "连续命中 → 额外分数", "连击、得分", "对照同一步启用与禁用连击时的分数"),
    gene("shield", "单次容错", "允许碰到一次障碍。", "pulse",
         "碰撞 → 消耗容错", "容错余额", "对照一次碰撞与二次碰撞"),
    gene("fee", "换轨成本", "每次切换消耗一分，需要平衡路线与收益。", "pulse",
         "换轨 → 扣分", "换轨数、得分", "换轨前后额外扣除一分"),
)}


class MechanicRequest(TuningRevision):
    mode: Literal["invent", "compose", "teach"]
    family: Family = "ice"
    intent: str = Field("", max_length=600)
    genes: list[str] = Field(default_factory=list, max_length=10)
    seed: int = Field(123, ge=0, le=4294967295, strict=True)
    limit: int = Field(10, ge=4, le=14, strict=True)
    period: int = Field(2, ge=2, le=4, strict=True)
    delay: int = Field(2, ge=1, le=4, strict=True)
    seconds: int = Field(30, ge=5, le=120, strict=True)

    @model_validator(mode="after")
    def known_genes(self):
        if len(self.genes) != len(set(self.genes)) or set(self.genes) - GENES.keys():
            raise ValueError("请选择基因库内的机制，每项只能使用一次。")
        if self.mode != "compose" and self.genes:
            raise ValueError("自由指定基因请使用组合模式。")
        return self


class Solution(BaseModel):
    route: str
    score: int
    cost: int
    waits: int


class Lesson(BaseModel):
    family: Family
    objective: str
    genes: list[str]
    routes: list[Solution]
    miss: str
    demo_url: str = ""
    beat_ms: int = 0
    decisions: int
    witnesses: dict[str, str]
    mandatory_wait: bool
    prior: int
    states: int
    tried: int
    rejected: dict[str, int]


class MechanicIdea(BaseModel):
    title: str
    fingerprint: str
    gameplay_revision: str
    lessons: list[Lesson]
    url: str = ""


class MechanicResult(BaseModel):
    ideas: list[MechanicIdea]
    warnings: list[str]


def compatible(family, genes):
    selected = list(genes)
    for key in selected:
        gene = GENES[key]
        if family not in gene.families:
            raise ValueError(f"{gene.name}不能接入{FAMILIES[family]}，可用玩法有{'、'.join(FAMILIES[f] for f in gene.families)}。")
        for dependency in gene.requires:
            if dependency not in selected:
                selected.append(dependency)
        if set(gene.excludes).intersection(selected):
            raise ValueError(f"{gene.name}与所选机制冲突。")
    return sorted(selected)


def compile_lessons(intent, family):
    """Compile an explicit sequence. Reject unrecognized goals instead of silently relaxing them."""
    chunks = re.split(r"[\n；;。]+|[，,]?\s*第[一二三四五六七八九十\d]+关[：:、\s]*", intent.strip(" ，,。"))
    lines = [line.strip(" ，,。") for line in chunks if line.strip(" ，,。")]
    if not 2 <= len(lines) <= 6:
        raise ValueError("请为 2 至 6 关各写一个教学目标，每行一关或用「第一关、第二关」分开。")
    plans = []
    catalog = {g.name: key for key, g in GENES.items()}
    for i, line in enumerate(lines, 1):
        line, *extras = [word.strip() for word in re.split(r"[+＋]", line)]
        if any(word not in catalog for word in extras):
            raise ValueError(f"第 {i} 关附加机制未识别，请在加号后填写基因库中的完整机制名称。")
        if re.search("单键|换轨|节拍", line):
            family = "pulse"
        elif re.search("点灯|翻灯|灯阵", line):
            family = "lights"
        elif re.search("步行|迷宫|走格", line):
            family = "trail"
        elif re.search("滑行|冰面|冰湖", line):
            family = "ice"
        negative = r"不(?:需(?:要)?|用|要求|必|能|允许)?等待|无需等待|禁止等待"
        no_wait = bool(re.search(negative, line))
        wait = bool(re.search("等待|潮汐|等一", re.sub(negative, "", line)))
        collect = bool(re.search("收集|取印|印记|钥匙|拾取|延迟", line))
        choice = bool(re.search("两[条种个]|多[条种个]|多解|取舍|分岔|双解|奖励|岔路", line))
        if no_wait and (wait or "延迟" in line or set(extras) & {"延迟收益", "潮汐门"}):
            raise ValueError(f"第 {i} 关同时要求不等待和等待相关机制，请核对目标。")
        if collect and (wait or "延迟" in line):
            objective, selected = "combine", ["rune", "tide", "delay"]
        elif collect:
            objective, selected = "collect", ["rune"]
        elif wait:
            objective, selected = "wait", ["tide"]
        elif choice:
            objective, selected = "choice", []
        elif family == "pulse" and re.search("时机|节奏|节拍|连击", line):
            objective, selected = "rhythm", ["chain"]
        elif no_wait or re.search("基础|入门|移动|操作|滑行|步行|迷宫|走格|翻灯|点灯|换轨|起步", line):
            objective, selected = "intro", []
        else:
            raise ValueError(f"第 {i} 关目标未识别，请指定基础操作、等待、收集印记、组合或两种路线。")
        if choice:
            if objective != "choice":
                objective += "_choice"
            selected.append("chain" if family == "pulse" else "bonus")
        selected.extend(catalog[g] for g in extras)
        try:
            genes = compatible(family, list(dict.fromkeys(selected)))
        except ValueError as error:
            raise ValueError(f"第 {i} 关 · {error}") from None
        plans.append((family, objective, genes))
    return plans


def ideas(body):
    if body.mode == "teach":
        return [compile_lessons(body.intent, body.family)]
    if body.mode == "compose":
        return [[(body.family, "custom", compatible(body.family, body.genes))]]
    if not body.intent.strip():
        raise ValueError("请描述希望玩家获得的体验。")
    prompt = body.intent
    # Constrain the input model first, then rank legal compositions by
    # requested interactions. Tie-breaking only depends on the recipe seed.
    cues = {"pulse": r"单键|一[个只颗]?按[钮键]|换轨|节拍|one.button",
            "lights": "点灯|翻灯|灯阵|连锁", "ice": "滑行|冰面|冰湖", "trail": "步行|迷宫|走格"}
    explicit = [key for key, pattern in cues.items() if re.search(pattern, prompt, re.I)]
    families = explicit[:1] if "pulse" in explicit else (explicit or [body.family, *FAMILIES])
    terms = {"tide": "潮汐|时机|等待", "rune": "收集|资源|钥匙", "delay": "延迟|兑现|投资",
             "bonus": "奖励|分岔|取舍|高分", "fragile": "碎裂|消失|一次性", "rewind": "回溯|撤销|反悔|容错",
             "diagonal": "斜向|对角", "chain": "连续|连击|节奏", "shield": "保护|容错|护盾", "fee": "成本|扣分|代价"}
    wanted = {key for key, pattern in terms.items() if re.search(pattern, prompt)}
    ranked = {}
    for family in dict.fromkeys(families):
        pool = [key for key, g in GENES.items() if family in g.families]
        for n in range(1, min(3, len(pool)) + 1):
            for subset in combinations(pool, n):
                try:
                    bundle = tuple(compatible(family, subset))
                except ValueError:
                    continue
                priority = 4 * len(wanted.intersection(bundle)) + int(family == families[0]) * 2
                priority -= abs(len(bundle) - 2)
                tie = content_revision(f"{body.seed}:{family}:{bundle}".encode())
                ranked[family, bundle] = (priority, tie)
    selected = []
    while ranked and len(selected) < 3:
        def rank(pair):
            overlap = max((len(set(bundle) & set(pair[1])) / len(set(bundle) | set(pair[1]))
                           for _, bundle in selected), default=0)
            priority, tie = ranked[pair]
            return priority - overlap * 3, tie

        pair = max(ranked, key=rank)
        selected.append(pair)
        ranked.pop(pair)
    return [[(family, "custom", list(bundle))] for family, bundle in selected]


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


@lru_cache(maxsize=96)
def _solve(spec_json, rules, search):
    # Only trusted, packaged pure functions execute. User choices are JSON arguments.
    ctx = quickjs.Context()
    ctx.set_memory_limit(32 * 1024 * 1024)
    ctx.set_time_limit(2.5)
    try:
        ctx.eval(rules)
        ctx.eval(search)
        return json.loads(ctx.eval("value => JSON.stringify(solveLesson(JSON.parse(value)))")(spec_json))
    except quickjs.JSException:
        raise ValueError("已达到本次搜索的计算上限，请更换种子或减少机制。") from None


def _tuning(body, seconds, levels):
    genes = {gene for level in levels for gene in level["genes"]}
    fields = []
    if any(level["family"] != "pulse" for level in levels):
        fields.append(("turn_limit", "步数上限", body.limit, 3, 30, "步"))
        fields.append(("efficiency", "每省一步的胜利奖励", 0, 0, 5, "分"))
    if "tide" in genes:
        fields.append(("gate_period", "潮汐周期", body.period, 2, 5, "步"))
    if "delay" in genes:
        fields.append(("maturity", "印记成熟", body.delay, 1, 6, "步"))
    if any(level["family"] == "pulse" for level in levels):
        fields.extend([("round_seconds", "换轨时长", seconds, 5, 120, "秒"),
                       ("score_delta", "换轨额外目标", 0, -2, 5, "分")])
    fields.extend([("win_reward", "通关额外奖励", 0, 0, 20, "分"),
                   ("warning_turns", "剩余步数提醒", 2, 0, 5, "步")])
    return GameTuning(version=1, parameters=[
        dict(id=key, name=name, value=value, min=lo, max=hi, unit=unit, step=1)
        for key, name, value, lo, hi, unit in fields
    ]).model_dump()


def _build(body, plan, variant, assets):
    catalog = []
    lessons, levels, prior = [], [], {}
    seconds = body.seconds
    close = False
    if body.mode == "invent":
        close = bool(re.search("差一|险胜|接近|惜败", body.intent))
        if "一分钟" in body.intent:
            seconds = 60
        if found := re.search(r"(\d{1,3})\s*秒", body.intent):
            seconds = max(5, min(int(found[1]), 120))
    for i, (family, goal, genes) in enumerate(plan):
        spec = dict(family=family, objective=goal, genes=genes, seed=(body.seed + variant * 271 + i * 1031) % 2**32,
                    limit=body.limit, period=body.period, delay=body.delay, seconds=seconds, close=close,
                    prior=prior.get(family, []))
        result = _solve(_json(spec), assets["mechanic-rules.js"], assets["mechanic-search.js"])
        if "level" not in result:
            counts = "、".join(f"{REASONS[k]} {v}" for k, v in result["rejected"].items())
            raise ValueError(f"第 {i + 1} 关在预算内未找到满足约束的地图（{counts}）。请更换种子或放宽步数。")
        prior.setdefault(family, []).extend(item["route"] for item in result["routes"])
        names = [GENES[g].name for g in genes]
        lessons.append(Lesson(**{**result, "family": family, "objective": GOALS[goal], "genes": genes,
                                 "beat_ms": int(seconds * 1000 / result["level"]["width"] + .5) if family == "pulse" else 0,
                                 "rejected": {REASONS[k]: v for k, v in result["rejected"].items()}}))
        levels.append(dict(**result["level"], name=FAMILIES[family], objective=GOALS[goal], labels=names))
        catalog.extend(names)
    title = ("星渡 · 教学旅程" if body.mode == "teach" else
             levels[0]["name"] + (" · " + "与".join(catalog[:2]) if catalog else ""))
    files = {name: assets[name].encode() for name in ("mechanic-rules.js", "mechanic-game.js", "mechanic.css")}
    files["index.html"] = assets["mechanic.html"].encode()
    files["course.json"] = _json(dict(title=title, levels=levels)).encode()
    files["tuning.json"] = _json(_tuning(body, seconds, levels)).encode()
    hashes = {key: content_revision(data) for key, data in files.items()}
    fingerprint = content_revision(_json(dict(request=body.model_dump(), lessons=[l.model_dump() for l in lessons],
                                              files=hashes)).encode())
    # A portable recipe compares the playable rules and levels independently
    # of the source project's revision, temporary preview URLs and styling.
    gameplay = {name: hashes[name] for name in ("mechanic-rules.js", "course.json", "tuning.json")}
    return MechanicIdea(title=title, fingerprint=fingerprint, lessons=lessons,
                        gameplay_revision=content_revision(_json(gameplay).encode())), files


def generate(body):
    plans = ideas(body)
    assets = {name: (ASSETS / name).read_text("utf-8") for name in (
        "mechanic-rules.js", "mechanic-search.js", "mechanic.html", "mechanic-game.js", "mechanic.css")}
    results, warnings = [], []
    for index, plan in enumerate(plans):
        try:
            results.append(_build(body, plan, index, assets))
        except ValueError as error:
            warnings.append(f"候选 {index + 1} · {error}")
    if not results:
        raise ValueError(" ".join(warnings))
    return results, warnings


def validation(idea):
    return ValidationBrief(question=f"玩家能否独立掌握{idea.title}，并说出影响结果的选择？",
        features=list(dict.fromkeys(l.objective for l in idea.lessons))[:3],
        keep_if="试玩者能独立完成目标并解释至少一个有效选择。",
        change_if="试玩者只能靠重复固定输入或提示完成目标。")

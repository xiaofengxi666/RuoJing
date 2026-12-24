"""Conservative Chinese turn clauses. Keep facts from the frozen goal separate from optional controls."""
import re
from dataclasses import asdict

from .requirement_rules import _DEFAULTS, _NUM, _PAIR, _PHASE, _PRESS, _RESET, _TARGET, _UNSAFE, _ZERO, _key, _number
from . import turn_search
from .turn_model import Rules, State, witnesses


TRIGGER = re.compile(r"撤回|撤销|悔棋|undo|体力|电量|格电|能量|钥匙|解锁|第二关|否则失败|否则判负", re.I)
_BUTTONS = {**_DEFAULTS, "undo": ["KeyZ", "#undo"], "enter": ["KeyE", "#enter"],
            "wait": ["KeyW", "#wait"], "charge": ["KeyC", "#charge"], "skip": ["KeyS", "#skip"]}
_NAMES = {"start": "开始", "restart": "重开", "core": "主要操作", "undo": "撤回",
          "enter": "进入第二关", "charge": "补充资源", "wait": "等待一回合", "skip": "跳过"}
_MAIN = r"采集|收集|采矿|挖矿|开采|点灯|攻击|放行|出击|行动"
_RESOURCE = r"体力|能量|电量|电"
_REFILL = r"休息|补给|补充|补电|充电|恢复"
_CONTROL = {"restart": r"重新开始|重开|再来|新一局|重玩", "start": r"开局|开始|进入游戏",
            "enter": r"进入第二关|进门|开门", "undo": r"撤回|撤销|悔棋", "skip": r"跳过",
            "wait": r"等待", "charge": rf"{_REFILL}|补{_NUM}(?:点|格)?(?:{_RESOURCE})", "core": _MAIN}
_UNSUPPORTED = re.compile(r"负数|多步|无限撤|不允许|不可|无法|忽略|也能|也可|不必|例子|可选|"
                          r"概率|随机|倒计时|超时|每秒|锁死|继承|保留|不清零|回菜单|不消耗|自动补|自动恢复|"
                          r"提前.{0,8}结算|立即结算|提前达标|中途结算|不占回合|不计回合|不算回合")
_SMALL = rf"({_NUM})"
# Recognized clauses must stand on their own. Conflicting or partial mechanisms never
# silently degrade into a press-only plan.
_CLAUSES = {
    "undo": r"(?:每次(?:有效)?(?:操作|行动|决定)后)?(?:可以|可|允许|支持)?(?:撤回|撤销|悔棋)(?:上一步|一步|上一次(?:操作|行动))",
    "single": r"(?:连续|重复|第二次)(?:撤回|撤销|悔棋)(?:均)?无效",
    "score": rf"每(?:次)?({_MAIN})(?:一次)?(?:加|得|增加|获得)[一1]分",
    "initial": rf"(?:[\u4e00-\u9fa5]{{1,4}})?(?:初始|开局)(?:有|为)?{_SMALL}(?:点|格)?({_RESOURCE})",
    "initial_named": rf"(?:初始|开局)({_RESOURCE})(?:有|为)?{_SMALL}(?:点|格)?",
    "initial_resource": rf"({_RESOURCE})(?:初始|开局)(?:有|为)?{_SMALL}(?:点|格)?",
    "capacity": rf"({_RESOURCE})?(?:上限|最大值|最多)(?:为|有)?{_SMALL}(?:点|格)?({_RESOURCE})?",
    "cost": rf"(?:每次)?({_MAIN})(?:一次)?(?:消耗|耗费|耗){_SMALL}(?:点|格)?({_RESOURCE})"
            rf"(?:(?:并|可|并且)?(?:得|加|获得)([一1]分|[一1]把钥匙))?",
    "refill": rf"(?:每次)?(?:{_REFILL})(?:一次)?(?:恢复|补充|回复|增加|回)?{_SMALL}(?:点|格)?({_RESOURCE})",
    "empty": rf"({_RESOURCE})不足时?({_MAIN})无效",
    "keys_zero": r"(?:第一关)?(?:初始|开局)(?:有|为)?[0零]把钥匙",
    "key": r"每次(收集|拾取|获得)(?:获得)?[一1]把钥匙",
    "unlock": rf"集齐{_SMALL}把钥匙(?:后)?(?:(?:还)?(?:需|需要|要|再)?等待?{_SMALL}回合)?(?:才能|方可|即可|就能)?解锁第[二2]关",
    "locked": r"提前(?:进入|进门|开门)(?:第[二2]关)?无效",
    "step_limit": rf"(?:限|最多|必须在){_SMALL}步(?:内)?(?:通关|进入第二关)",
    "step_cost": r"每次操作(?:都)?(?:计|算|消耗)[一1]步",
    "enter": r"进入第[二2]关(?:即|就|后|即为)?(?:通关|胜利|结算)",
    "rounds": rf"(?:共|一共|总共)?{_SMALL}(?:个)?回合(?:后)?(?:自动)?(?:结束|结算)?",
    "victory": rf"(?:结束时|结算时|最终)?(?:满|达到|至少){_SMALL}分(?:即|则|为|算)?(?:胜利|获胜|判胜)",
    "loss": r"否则(?:失败|判负)",
    "skip": r"跳过(?:本回合)?(?:不加分|不得分|不计分)",
    "charge_turn": rf"(?:{_REFILL})(?:也|会)?(?:消耗|占用|算)[一1]回合",
    "full_turn": rf"(?:{_REFILL})(?:即使)?已满也(?:消耗|占用)(?:这)?[一1]回合",
    "rewards": rf"(?:分别装载|每回合(?:的)?奖励依次为)({_NUM}(?:、{_NUM}){{1,7}})(?:袋信|分)?",
    "deliver": rf"(?:消耗|耗){_SMALL}(?:点|格)?({_RESOURCE})放行当前([\u4e00-\u9fa5]{{1,6}})并送达全部(?:信袋|货物)",
    "supply": rf"补{_SMALL}(?:点|格)?({_RESOURCE})",
    "forfeit": r"放弃当前([\u4e00-\u9fa5]{1,6})",
    "no_power": r"(?:没电|零电|电量不足)时不能放行",
    "total": rf"{_SMALL}回合结束(?:后)?显示(?:总送达量|总分)",
}
_CLAUSES = {name: re.compile(pattern) for name, pattern in _CLAUSES.items()}


def _int(raw):
    n = _number(raw)
    if n != int(n) or not 0 <= n <= 99:
        raise ValueError("仅接受小整数")
    return int(n)


def _controls(clause, bindings, sources):
    clean, n = _PAIR.subn("", clause)
    if not n:
        return clause
    if n != 1:
        raise ValueError("同一分句内输入映射不明确")
    marks = [k for k, p in _CONTROL.items() if re.search(p, clean)]
    if marks == ["restart", "start"] and "重新开始" in clean:
        marks = ["restart"]
    if not marks and (_PRESS.fullmatch(clause) or _PRESS.fullmatch(clean)):
        marks = ["core"]
    if len(marks) != 1:
        raise ValueError("操作与输入未一一对应")
    mark, = marks
    pair = _PAIR.search(clause)
    binding = [_key(pair[1]), pair[2]]
    if mark in bindings and bindings[mark] != binding:
        raise ValueError("同一动作存在多种绑定")
    bindings[mark] = binding
    sources["input_" + mark] = pair[0].strip()
    return clean


def _parse(text):
    sources, facts, bindings = {}, {}, {}
    if _UNSUPPORTED.search(text) or _UNSAFE.search(re.sub(r"(?:没电|零电|电量不足)时不能放行", "", text)):
        raise ValueError("包含其他条件")
    if phase := _PHASE.search(text):
        sources["phase"] = phase[0]
        text = _PHASE.sub("", text)
    if "phase" in text:
        raise ValueError("阶段约定不明")
    for raw in re.split(r"[，,。；;！!\n]", text):
        if not (part := raw.strip()):
            continue
        clause = re.sub(r"\s+", "", _controls(part, bindings, sources))
        if re.fullmatch(r"(?:制作|做|开发)(?:一款|一个)?(?:回合|回合制|钥匙|体力)游戏", clause):
            continue
        if not clause:
            continue
        for name, pattern in _CLAUSES.items():
            if match := pattern.fullmatch(clause):
                values = match.groups()
                break
        else:
            if _ZERO.fullmatch(clause):
                name, values = "zero", ()
            elif goal := _TARGET.fullmatch(clause):
                name, values = "target", goal.groups()
            elif _RESET.fullmatch(clause):
                name, values = "reset", ()
            elif _PRESS.fullmatch(clause):
                name, values = "score", ()
            elif _PAIR.search(part) and any(re.fullmatch(p, clause) for p in _CONTROL.values()):
                continue
            elif re.fullmatch(r"(?:观测字段)?(?:score为送达总袋数|power为剩余电量)", clause):
                continue
            elif (TRIGGER.search(clause) and not re.fullmatch(r"(?:制作|做)(?:一款|一个)?.{0,10}游戏", clause)
                  or re.search(r"#[A-Za-z_]|[A-Za-z]键|键盘[A-Za-z]|按[A-Za-z]|观测字段|计数字段|"
                               r"消耗|回复|恢复|上限|不足|奖励|满电|用完|第二次|等待|每次|每按|"
                               r"得分|加分|跳过|不扣|仍可|归零|翻倍|反例|演示|示范|备选|改成|不支持|"
                               r"回合|无效|才可|才能|赢|输掉|胜利|通关|失败|"
                               r"[0-9零一二两三四五六七八九十](?:点|格|分|步|次|关|秒)|"
                               r"长按|滑动|方向键|拖动|摇杆|专用|重开后|初始|开局", clause)):
                raise ValueError("存在未识别的行为要求")
            else:
                continue
        if name == "initial_resource":
            name = "initial_named"
        if name in facts:
            raise ValueError("重复声明条件")
        facts[name], sources[name] = values, part
    return facts, sources, bindings


def _parameters(f, *, diagnose=False):
    if "single" in f and "undo" not in f:
        raise ValueError("撤回条件不完整")
    options = dict(undo="undo" in f, single="single" in f)
    weighted = "rewards" in f
    used = {"reset", "undo", "single"}
    if weighted:
        used |= {"rewards", "deliver", "supply", "forfeit", "no_power", "full_turn", "total"}
        if not {"forfeit", "no_power", "full_turn"} <= f.keys():
            raise ValueError("缺少补充规则")
        rewards = tuple(_int(item) for item in f["rewards"][0].split("、"))
        rounds = _int(f["total"][0])
        if not all(rewards) or rounds != len(rewards):
            raise ValueError("回合奖励数量不匹配")
        options.update(rounds=rounds, rewards=rewards, full_turn=True)
        finish, target = "total", 0
    elif "unlock" in f:
        used |= {"unlock", "key", "keys_zero", "locked", "enter"}
        if not {"keys_zero", "locked", "enter"} <= f.keys():
            raise ValueError("第二关条件不完整")
        finish, target = "gate", _int(f["unlock"][0])
        options["delay"] = _int(f["unlock"][1] or "0")
        if not 1 <= target <= 6 or options["delay"] > 3:
            raise ValueError("解锁条件超出推演范围")
    else:
        used |= {"score", "zero"}
        if "zero" not in f:
            raise ValueError("起始分数未声明")
        if "rounds" in f:
            used |= {"rounds", "victory", "loss"}
            finish, target = "verdict", _int(f["victory"][0])
            options["rounds"] = _int(f["rounds"][0])
            if ("loss" not in f or not 2 <= options["rounds"] <= 8 or target < 1
                    or not diagnose and target > options["rounds"]):
                raise ValueError("胜负条件不完整")
        else:
            used.add("target")
            finish, target = "target", _int(f["target"][0])
            if not 2 <= target <= 12:
                raise ValueError("目标分数超出推演范围")
    if weighted or "cost" in f:
        used |= {"initial", "initial_named", "capacity"}
        if "initial_named" in f:
            if "initial" in f:
                raise ValueError("重复声明初始资源")
            resource, start = f["initial_named"]
        else:
            start, resource = f["initial"]
        before, bound, after = f["capacity"]
        initial, capacity = _int(start), _int(bound)
        if weighted:
            amount, spend, item = f["deliver"]
            value, gain = f["supply"]
            if resource not in {"电", "电量"} or f["forfeit"] != (item,):
                raise ValueError("电量约束不匹配")
        else:
            used |= {"cost", "refill", "empty"}
            verb, amount, spend, reward = f["cost"]
            value, gain = f["refill"]
            if f["empty"] != (resource, verb):
                raise ValueError("无效动作与消耗不匹配")
            if reward:
                if reward.endswith("钥匙") != (finish == "gate") or "score" in f or "key" in f:
                    raise ValueError("每步收益不匹配")
            elif f.get("key" if finish == "gate" else "score") != (verb,):
                raise ValueError("缺少每步收益")
            if finish == "verdict":
                if "charge_turn" not in f and "full_turn" not in f:
                    raise ValueError("补充资源是否占回合不明确")
                used |= {"charge_turn", "full_turn"}
                options["full_turn"] = "full_turn" in f
        cost, refill = _int(amount), _int(value)
        types = {resource, spend, gain, before, after} - {None}
        if (not 0 <= initial <= capacity <= 8 or not 1 <= cost <= capacity or not 1 <= refill <= capacity
                or not (len(types) == 1 or types <= {"电", "电量"})):
            raise ValueError("资源范围或类型不一致")
        options.update(initial=initial, capacity=capacity, cost=cost, refill=refill)
    else:
        if ("key" if finish == "gate" else "score") not in f:
            raise ValueError("缺少每步收益")
        if finish == "verdict":
            used.add("skip")
            if "skip" not in f:
                raise ValueError("缺少跳过操作")
    if f.keys() - used or finish == "target" and not (options.get("cost") or options["undo"]):
        raise ValueError("不兼容的条件")
    return Rules(finish, target, **options)


def design(text, rule=None):
    """An impossible win or loss is worth reporting even without a valid pair of routes."""
    if not text or not TRIGGER.search(text):
        return None
    try:
        if rule and rule["kind"] == "turns":
            return turn_search.analysis(Rules(**rule["model"]))
        facts, _, _ = _parse(text)
        limit = None
        if "step_limit" in facts:
            if "step_cost" not in facts or "unlock" not in facts:
                return None
            limit = _int(facts.pop("step_limit")[0])
            facts.pop("step_cost")
        model = _parameters(facts, diagnose=True)
        study = turn_search.analysis(model, step_limit=limit)
        if (limit is not None or study["status"] in {"unreachable", "limited"}
                or "winning_paths" in study and study["winning_paths"] == study["paths"]):
            return study
    except (ValueError, KeyError):
        return None


def compile_turns(text):
    from .turn_play import fits

    try:
        facts, sources, bindings = _parse(text)
        model = _parameters(facts)
        paths = dict(witnesses(model))
        roles = ["start", *model.actions, "restart"]
        if model.undo:
            roles.append("undo")
        convention = not bindings
        if convention:
            if re.search(r"#[A-Za-z_]|空格|回车|[a-zA-Z]\s*键|键盘\s*[A-Za-z]|按\s*[A-Za-z]|观测字段", text):
                return None
            bindings = {key: list(_BUTTONS[key]) for key in roles}
        elif (set(bindings) != set(roles) or "phase" not in sources
              or any(len({value[i] for value in bindings.values()}) != len(roles) for i in range(2))):
            return None
        fields = list(model.fields(State()))
        if model.finish == "verdict":
            fields.append("outcome")
        # Store just a JSON-safe contract and witness actions. Derive states anew on replay.
        data = dict(asdict(model), rewards=list(model.rewards))
        rule = dict(kind="turns", model=data, sources=sources, missing=[], bindings=bindings,
                    convention=convention, fields=fields, paths={k: list(v) for k, v in paths.items()})
        if not fits(rule):
            return None
        if model.rounds:
            candidate = turn_search.comparison(model, paths, turn_search.search(model))
            if candidate:
                name, moves = candidate
                extra = dict(rule, paths={**rule["paths"], name: list(moves)})
                if fits(extra):
                    return extra
        return rule
    except (ValueError, KeyError):
        return None


def brief(rule):
    bindings = "，".join(f"{_NAMES[k]} {key}/{button}" for k, (key, button) in rule["bindings"].items())
    fields = "、".join(rule["fields"])
    meaning = ""
    if "outcome" in rule["fields"]:
        meaning += "结算时 outcome 用 won 或 lost。"
    if "level" in rule["fields"]:
        meaning += "level 用 1、2，keys 是钥匙数，unlocked 是第二关是否解锁的布尔值。"
    if "power" in rule["fields"]:
        meaning += "power 是剩余资源。"
    hint = ""
    if rule["convention"]:
        entries = ",".join(f"{key}:'{button[1:]}'" for key, button in rule["bindings"].values())
        hint = f"可定义 const buttons={{{entries}}} 并在回调里读取 buttons[event.code]。"
    return (f"已从用户要求识别回合规则。可按下列映射注册 keydown，在回调里用 event.code 查按钮 ID 并点击。{hint}"
            f"{bindings}。用只读 window.__ruojingInspect() 返回 {fields}，phase 用 ready、playing、done，重开进入 playing。"
            f"{meaning}核对控件和状态后系统会尝试双端试玩与边界检查。未收到报告请自行补测。")

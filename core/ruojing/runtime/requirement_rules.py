"""Compile explicit gameplay requirements from the frozen user goal, before any game code exists."""
import re
from decimal import Decimal

from ..acceptance import contract_hash


_NUM = r"(?:[0-9]{1,5}(?:\.[0-9]{1,3})?|[二三四五六七八九]?十[一二三四五六七八九]?|[零一二两三四五六七八九])"
_UNIT = r"(?:毫秒|秒|ms|s)"
_ONE = r"(?:1|一)"
_CAP = re.compile(rf"(?:同一|同个|每一?|单)(?:个)?(?:窗口|趟|拍|轮|回合)(?:内)?\s*"
                  rf"(?:至多|最多|只能|仅能|仅可|只可)(?:获得|得到|得|加|计分?|命中)\s*{_ONE}\s*(?:分|次)")
_PERIOD = re.compile(rf"每(?:隔|一?(?:趟|轮|拍|回合)(?:持续|用时|为|时长)?)?\s*({_NUM})\s*({_UNIT})", re.I)
_WINDOW = re.compile(rf"(?:计分|有效|得分|命中|首个?|判定)(?:时间)?(?:窗(?:口)?|区间|时段)(?:内)?"
                     rf"\s*(?:为|是|在|从|[:：=])?\s*({_NUM})\s*({_UNIT})?\s*"
                     rf"(?:到|至|[-~—–～])\s*({_NUM})\s*({_UNIT})", re.I)
_MIDDLE = re.compile(r"中间(?:的)?(?:三分之一|1/3)")
_COUNT = re.compile(rf"(?<![每.零一二两三四五六七八九十0-9])(?:共|总计|一共)?\s*({_NUM})\s*(?:趟|轮|拍|回合)(?=后|结束|共|[，,。；;\s]|$)")
_END = re.compile(rf"(?<![.0-9零一二两三四五六七八九十])({_NUM})\s*({_UNIT})\s*(?:结束后|后|时|到时)?(?:自动)?(?:结算|结束)", re.I)
_TARGET = re.compile(rf"(?:累计|累积|集齐|攒够|达(?:到)?|满|得够|计满)(?:获得|得分|得|到|至)?\s*({_NUM})\s*分"
                     rf"\s*(?:时|后)?(?:就|即|则)?(?:自动)?(?:结算|结束|通关)")
_PRESS = re.compile(rf"每(?:次(?:按下?|点击|点|敲|操作|触发)|(?:按下?|点击|点|敲|操作|触发)(?:{_ONE}次)?)"
                    rf"(?:\s*(?:空格键?|回车键?|Space|Enter|[A-Za-z]键?|#[A-Za-z_][a-zA-Z0-9_-]{{0,63}}|按钮))?"
                    rf"(?:\s*(?:或|/)\s*(?:点击?|按)?\s*#[a-zA-Z_][a-zA-Z0-9_-]{{0,63}})?"
                    rf"\s*(?:{_ONE}次)?\s*(?:就|可|则|都)?\s*"
                    rf"(?:加|得|增加|获得|\+)\s*{_ONE}\s*分", re.I)
_ZERO = re.compile(r"(?:开局|初始|起始|开始时)(?:分数|得分|计数|积分)?\s*(?:为|是|从|[:：=])?\s*(?:0|零)(?![.0-9])分?|从[零0]分开始")
_IDLE = re.compile(r"(?:静置|不操作|无操作|不按键)(?:全程|时|后|应|得分|计数|分数|应当|保持|必须|仍|为|是|\s){0,8}"
                   r"(?:(?:零|0)分|不得分|不计分|没有得分)")
_RESET = re.compile(r"(?:重开|重新开始|新一局)(?:后|时)?\s*(?:计数|积分|得分|分数|[a-zA-Z_]\w{0,30})?\s*"
                    r"(?:清零|归零|重置为[0零]|回到[0零]分)")
_COUNTER = re.compile(r"(?:观测字段|计数字段|分数字段|计分字段|得分字段|观测值|观测)\s*(?:为|用|是|[:：])?\s*"
                      r"([A-Za-z_][a-zA-Z0-9_]{0,31})(?![a-zA-Z0-9_.])"
                      r"(?:\s*(?:表示|记录|为|是|代表)[^，。；;,\n]{1,35})?")
_PHASE = re.compile(r"(?<![a-zA-Z_])phase\s*(?:用|为|是|取值为?|[:：=])?\s*ready[、,，/→\s]+"
                    r"playing[、,，/→\s]+done(?![a-zA-Z0-9_])")
_PAIR = re.compile(r"(?<![a-zA-Z0-9_])(?:按下?|用|键盘)?\s*(空格|回车|Enter|Space|(?:Key)?[a-zA-Z]|Digit[0-9])"
                   r"\s*键?\s*(?:或(?:者)?|和|对应|/|、)\s*(?:点(?:击)?|按下?|触控|轻触)?\s*"
                   r"(#[a-zA-Z_][a-zA-Z0-9_-]{0,63})(?![a-zA-Z0-9_#.-])", re.I)
_UNSAFE = re.compile(r"别用|并非|并不|不是|不得(?!分)|不许|不应|不能|不要|不要求|无需|不需要|禁止|取消|去掉|不再|改为|改成|示例|例如|举例|假设|可选|"
                     r"随机|加速|变速|倒扣|扣分|减分|惩罚|双倍|翻倍|倍率|连击|长按|按住|冷却|锁定|"
                     r"提前.{0,10}(?:结束|失败|失去|跳过|无机会)|(?:允许|可以)(?:重复|连续)得分|"
                     r"(?:结算|重开|重新开始|达到目标)[^，。；;\n]{0,20}(?:回到?|返回|进入)(?:首页|菜单)|"
                     r"(?:得|加|增加|奖励|(?<!累)计)\s*(?:[2-9]|[0-9]{2,}|[两二三四五六七八九十])\s*分|"
                     r"(?:开局|初始|起始)(?:分数|得分|计数|积分)?\s*(?:为|是|从|[:：=])?\s*(?:[1-9]|[一两二三四五六七八九十])")


_DEFAULTS = {"start": ["Enter", "#start"], "core": ["Space", "#act"], "restart": ["KeyR", "#restart"]}


def _number(value):
    if value.isascii():
        return Decimal(value)
    if "十" in value:
        tens, ones = value.split("十")
        return 10 * _number(tens or "一") + _number(ones or "零")
    return Decimal("零一二三四五六七八九".index(value.replace("两", "二")))


def _ms(value, unit):
    n = _number(value) * (1 if unit.lower() in ("ms", "毫秒") else 1000)
    if n != int(n):
        raise ValueError("Non-integral time")
    return int(n)


def _key(raw):
    key = {"空格": "Space", "space": "Space", "回车": "Enter", "enter": "Enter"}.get(raw.lower())
    if key:
        return key
    return "Digit" + raw[-1] if raw[-1].isdigit() else "Key" + raw[-1].upper()


def _pairings(text, sources):
    bindings = {}
    for clause in re.split(r"[，,。；;\n]", text):
        for match in _PAIR.finditer(clause):
            raw, selector = match.groups()
            key = _key(raw)
            if re.search(r"重新开始|重开|再来|新一局|重玩|重启", clause):
                mark = "restart"
            elif re.search(r"开局|开始|启动|进入游戏", clause):
                mark = "start"
            else:
                mark = "core"
            if mark in bindings and bindings[mark] != [key, selector]:
                raise ValueError("Ambiguous controls")
            bindings[mark] = [key, selector]
            sources[mark] = match[0].strip()
    return bindings


def _goal_text(goal):
    if not isinstance(goal, str) or not goal or len(goal) > 2000:
        return None
    text = re.split(r"\n\s*(?:项目背景|原有规则|原始需求|固定验收规格)\s*[:：]", goal, maxsplit=1)[0]
    if "```" in text or re.search(r"<(?:script|html)\b", text, re.I):
        return None
    return re.sub(r"“[^”]*”|「[^」]*」|《[^》]*》|\"[^\"]*\"|‘[^’]*’", " ", text)


def compile_rules(goal):
    """No inference from examples, source files, sampled state or the agent's own descriptions."""
    from .turn_requirements import TRIGGER, compile_turns

    if not (text := _goal_text(goal)):
        return None
    if TRIGGER.search(text):
        return compile_turns(text)
    if _UNSAFE.search(text) or not (_CAP.search(text) or _PRESS.search(text)):
        return None
    try:
        return _compile(text)
    except ValueError:
        return None


def _compile(text):
    sources = {}

    def fact(name, pattern, value=lambda m: True):
        matches = list(pattern.finditer(text))
        if not matches:
            return None
        values = {value(m) for m in matches}
        if len(values) != 1:
            raise ValueError("Conflicting requirements")
        sources[name] = matches[0][0].strip()
        return values.pop()

    path = fact("counter", _COUNTER, lambda m: m[1])
    if (path and path not in {"score", "hits", "points"} and not re.search(
            r"得分|计分|计数|分数|总分|积分|命中|接住|次数|数量|枚数|收集|计入|数[。；，,\s]?$", sources["counter"])):
        return None
    if path in {"phase", "status", "constructor", "prototype", "__proto__"}:
        return None
    idle = bool(fact("idle", _IDLE))
    reset = bool(fact("reset", _RESET))
    zero = bool(fact("zero", _ZERO) or idle or reset)
    cap = fact("limit", _CAP)
    period = duration = window = None
    if cap:
        if _TARGET.search(text) or _PRESS.search(text):
            return None
        period = fact("period", _PERIOD, lambda m: _ms(m[1], m[2]))
        window = fact("window", _WINDOW, lambda m: (_ms(m[1], m[2] or m[4]), _ms(m[3], m[4])))
        if fact("middle", _MIDDLE):
            if not period or not re.search(r"匀速|时间的?中间|每(?:趟|轮|拍)的?中间", text):
                return None
            middle = ((period + 2) // 3, 2 * period // 3)
            if window and window != middle:
                return None
            window = middle
        if not window or not (600 <= window[0] and window[0] + 600 <= window[1] <= 10000):
            return None
        if period is not None and window[1] > period:
            return None
        duration = fact("end", _END, lambda m: _ms(m[1], m[2]))
        count = fact("rounds", _COUNT, lambda m: _number(m[1]))
        if duration == 0 or count == 0:
            return None
        if duration and period:
            if duration % period or count is not None and count * period != duration:
                return None
            count = duration // period
        elif count and period and duration is None and re.search(r"(?:轮|趟|拍|回合)(?:结束)?后?自动结算", text):
            duration = int(count * period)
        kind = "hit_window"
    else:
        if not fact("increment", _PRESS) or _WINDOW.search(text) or _PERIOD.search(text) or _END.search(text):
            return None
        count = fact("target", _TARGET, lambda m: _number(m[1]))
        if not count:
            return None
        kind = "per_press"
    if count is not None and (count != int(count) or not 2 <= count <= 12):
        return None
    bindings = _pairings(text, sources)
    missing = [k for k in ("start", "core", "restart") if k not in bindings]
    if not path:
        missing.append("counter")
    if not fact("phase", _PHASE):
        missing.append("phase")
    if not zero:
        missing.append("zero")
    if cap and (not period or not duration or duration > 20000):
        missing.append("duration")
    # A creator may opt into a small, fixed control convention. Missing gameplay
    # facts such as the starting score and end condition are never defaulted.
    convention = False
    if not bindings and zero and "duration" not in missing and not re.search(
            r"#[A-Za-z_]|(?:按|用|键盘)(?:一次)?\s*(?:[a-zA-Z0-9]|回车|方向)|[a-zA-Z]\s*键|按钮.{0,5}(?:名|ID)|"
            r"摇杆|拖动|滑动|鼠标|点击.{1,6}(?:物体|目标|敌人)|(?:手机|桌面)专用", text):
        if not path and not re.search(r"观测字段|计数字段|分数字段", text):
            path = "score"
            missing.remove("counter")
        if path and ("phase" not in text or "phase" not in missing):
            convention = True
            bindings = {k: list(v) for k, v in _DEFAULTS.items()}
            missing = [k for k in missing if k not in {*bindings, "phase"}]
    if not path and not bindings:
        return None
    return dict(convention=convention, kind=kind, counter=path, count=int(count) if count else None, period_ms=period,
                duration_ms=duration, hit_window_ms=list(window) if window else None, idle_zero=idle,
                reset_zero=reset, bindings=bindings, missing=missing, sources=sources)


def freeze(run, *, explicit_only=False):
    """Only the original untruncated user goal can opt a fresh run in."""
    contract = run.get("acceptance") or {}
    if ((run.get("remix_route") or {}).get("kind") != "original" or contract.get("scope") != "game"
            or not contract.get("goal") or contract["goal"] != run.get("prompt", "").strip()):
        return
    from .turn_requirements import design
    checksum = contract_hash(contract)
    rules = compile_rules(contract["goal"])
    if explicit_only and (not rules or rules["missing"] or rules["convention"]):
        return
    if rules:
        run["game_production"]["play_rules"] = dict(rules, contract=checksum)
    if not explicit_only and (study := design(_goal_text(contract["goal"]), rules)):
        run["game_production"]["turn_search"] = dict(study, contract=checksum)


def design_brief(run):
    from . import turn_requirements, turn_search

    stored = (run.get("game_production") or {}).get("turn_search")
    contract = run.get("acceptance") or {}
    if not isinstance(stored, dict) or stored.get("contract") != contract_hash(contract):
        return ""
    study = turn_requirements.design(_goal_text(contract.get("goal")), active(run))
    if study and dict(study, contract=stored["contract"]) == stored:
        return turn_search.brief(study)
    return ""


def active(state):
    """Rebind only to the original contract. A saved hint may not supply new inputs."""
    rule = (state.get("game_production") or {}).get("play_rules")
    contract = state.get("acceptance") or {}
    if isinstance(rule, dict) and rule.get("contract") == contract_hash(contract):
        spec = compile_rules(contract.get("goal"))
        if spec and dict(spec, contract=rule["contract"]) == rule:
            return dict(spec, contract=rule["contract"])


def ready(state, rule=None):
    rule = rule or active(state)
    return bool(rule and not rule["missing"] and any(
        c["path"] in {"index.html", "src/main.js"} and not c.get("deleted") for c in state.get("file_changes", ())))


def source_matches(rule, files):
    """A readiness check only. No selectors, rules or expected values are learned here."""
    from .play_hints import _MAIN_SCRIPT, candidates

    entry = files.get("index.html", "")
    sources = [candidates(entry)] if entry else []
    if files.get("src/main.js") and (not entry or _MAIN_SCRIPT.search(entry)):
        sources.append(candidates(files["src/main.js"], entry=entry))
    buttons = {button for source in sources for button in source.buttons}
    for source in sources:
        fields = set(rule["fields"]) if rule["kind"] == "turns" else {"phase", rule["counter"]}
        if not fields <= set(source.fields):
            continue
        if not {"ready", "playing", "done"} <= set(source.phases):
            continue
        pairs = dict(item.split("→") for item in source.bindings)
        if rule["convention"] and not all(pairs.get(key) == button for key, button in rule["bindings"].values()):
            continue
        if all(key in source.keys and button in buttons and pairs.get(key, button) == button
               for key, button in rule["bindings"].values()):
            return True
    return False


def brief(rules):
    if rules["kind"] == "turns":
        from .turn_requirements import brief as turn_brief
        return turn_brief(rules)
    if rules["missing"]:
        if rules["kind"] == "hit_window" and rules["counter"] and "zero" not in rules["missing"]:
            return ("已识别首窗计分约束。可在普通试玩计划里给开局与第一次命中标 at_ms 和实际计数字段，"
                    "与要求对应时自动补测提前和重复输入。")
        return ""
    if rules["kind"] == "per_press":
        label = f"每次加一分，累计 {rules['count']} 分结算"
    else:
        left, right = rules["hit_window_ms"]
        label = f"每轮 {rules['period_ms']} 毫秒，首窗 {left} 至 {right} 毫秒，单轮最多得一分"
    hint = ""
    if rules["convention"]:
        hint = ("可选用按钮 #start、#act、#restart，在 keydown 里按 event.code 查"
                " {Enter:'start', Space:'act', KeyR:'restart'} 并点击对应按钮。"
                f"用只读 __ruojingInspect 返回 phase（ready、playing、done）和 {rules['counter']}，重开进入 playing。")
    return (f"已从用户要求识别{label}。{hint}检测到约定的控件与只读字段后，系统会尝试直接实测两端，"
            "无需另写试玩计划。未收到报告时请自行补测。")


def walk_data(rule):
    """Build ordinary milestones so all existing validation and page limits apply."""
    if rule["missing"]:
        raise ValueError("尚缺开始、操作、计数、结算或重开约定。")
    if rule["kind"] == "turns":
        from .turn_play import walk_data as turn_walk
        return turn_walk(rule)
    steps = []

    def action(mark, label, value, path="phase", at=None):
        key, target = rule["bindings"][mark if mark in ("start", "restart") else "core"]
        steps.append(dict(mark=mark, label=label, key=key, touch=target, value=value, path=path, at_ms=at))

    def wait(ms):
        while ms > 0:
            steps.append(dict(wait=min(ms, 5000)))
            ms -= 5000

    counter, window = rule["counter"], rule["hit_window_ms"]
    action("start", "开始游戏", "playing", at=0 if window else None)
    if "zero" in rule["sources"] and not window:
        steps.append(dict(label="初始计数为零", path=counter, value=0))
    for i in range(rule["count"]):
        mark = "core" if i == 0 else "peak" if i == rule["count"] - 1 else None
        when = i * rule["period_ms"] + sum(window) // 2 if window else None
        action(mark, f"第 {i+1} 次得分", i+1, counter, when)
    if window:
        wait(rule["duration_ms"] - when + 250)
    steps.append(dict(mark="ending", label="检查结算", value="done"))
    action("restart", "开始新一局", "playing")
    if rule["reset_zero"]:
        steps.append(dict(label="新局计数清零", path=counter, value=0))
    if rule["idle_zero"] and window:
        wait(rule["duration_ms"] + 250)
        steps.append(dict(label="静置也到达结算", value="done"))
        steps.append(dict(label="静置无收益", path=counter, value=0))
    return dict(steps=steps, hit_window_ms=window)

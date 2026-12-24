"""Choose a bundled Web template from explicit mechanics and install it in a fresh workspace."""
import hashlib
import re
from functools import lru_cache

from .storage import FileConflictError
from .template_manifest import BUNDLED_EXAMPLES, BUNDLED_STARTERS, bundled_scenarios, read_bundled_file, read_bundled_manifest

WIND = "tpl_00000000100d"
TIDELINE = "tpl_00000000ad01"
CHARACTER_STYLE = r"二次元|日系动漫|动漫风|角色立绘|\banime\b"
OPERATOR_PLACEMENT = (r"高低台|高台[和与、]低台|干员的?(?:部署|布阵)|(?:部署|布置|放置)(?:不同|多名|多种)?干员|"
                      r"\b(?:operator deployment|deploy(?:ing)? operators?|high and low ground)\b")

# These match the playable rule or control loop, independently of theme words.
ROUTES = (
    ("tpl_000000001001", "2d", r"传送带分拣|分拣(?:货物|果酱|包裹)|\b(?:conveyor sorting|sorting game)\b"),
    ("tpl_000000001002", "2d", r"节奏(?:音游|游戏)|音符(?:顺序|节奏)|\b(?:rhythm game|rhythm puzzle)\b"),
    ("tpl_000000001003", "2d", r"二维飞行跑酷|2d\s*飞行跑酷|滑翔(?:避障|跑酷)|\b(?:glider runner|gliding obstacle game)\b"),
    ("tpl_000000001004", "2d", r"竖屏(?:接住|接落)|接落物|\b(?:catch falling objects|portrait catch game)\b"),
    ("tpl_000000001005", "2d", r"管线解谜|连通水管|旋转水管|\b(?:pipe puzzle|pipe rotation)\b"),
    ("tpl_000000001006", "2d", r"推箱子|推箱谜题|\b(?:sokoban|box-pushing puzzle)\b"),
    ("tpl_000000001007", "2d", r"灯阵|相邻灯|翻转灯光|\b(?:lights out|toggle adjacent lights)\b"),
    ("tpl_000000001008", "2d", r"渡河解谜|渡船解谜|狼羊菜|\b(?:river crossing puzzle|ferry puzzle)\b"),
    ("tpl_000000001009", "2d", r"分配灌溉|温室灌溉|逐日分水|\b(?:irrigation management|water allocation game)\b"),
    ("tpl_00000000100a", "2d", r"(?:茶饮|咖啡|饮品)(?:订单|经营)|按订单冲泡|\b(?:drink order game|tea shop game)\b"),
    ("tpl_00000000100b", "2d", r"线索(?:调查|叙事)|信件解谜|\b(?:investigative fiction|clue-based narrative)\b"),
    ("tpl_00000000100c", "2d", r"视觉小说|分支叙事|分支剧情|\b(?:visual novel|branching fiction)\b"),
    (WIND, "2d", r"塔防|\btower defen[cs]e\b"),
    ("tpl_00000000100e", "2d", r"冰[面湖][^，。；]{0,18}(?:滑行|滑到|解谜|益智)|滑行解谜|\b(?:ice puzzle|sliding on ice|ice sliding)\b"),
    ("tpl_00000000100f", "3d", r"水下探索|潜航探测|\b(?:underwater exploration|submarine exploration)\b"),
    ("tpl_000000001010", "3d", r"地标(?:探索|测绘)|(?:3d|三维)\s*.{0,10}(?:探索|测绘)|\b3d exploration\b"),
    ("tpl_00000000d311", "2d", r"骑车投递|骑行(?:送信|投递)|\b(?:bike courier|bicycle delivery)\b"),
    ("tpl_00000000ec01", "2d", r"仓储经营|货栈经营|港口贸易|\b(?:warehouse management|port trading)\b"),
    ("tpl_00000000ca01", "2d", r"槽位(?:分拣|整理|消除)|同色(?:上车|装车|排队)|按颜色(?:上车|装车)|\b(?:slot sorting|colou?r queue (?:sort|puzzle))\b"),
    ("tpl_00000000cb01", "3d", r"(?:倍率|数值|加减)门|尸潮|跑道射击|\b(?:crowd runner|gate runner|lane shooter)\b"),
    ("tile-stack", "2d", r"叠叠消|(?:堆叠|叠层|叠放)(?:三消|消除)|(?:七|7)\s*格卡槽|\b(?:tile stack(?:ing)? match|stacked tile (?:match|puzzle)|triple tile match)\b"),
    ("merge-drop", "2d", r"合成掉落|掉落合成|物理合成|(?:两只|两个|相同|同级|同类)[^，。；]{0,8}合(?:成|体)(?:更大|升级|下一级)|\b(?:merge[- ]drop|drop(?:-| and )merge)\b"),
    # Retired examples still count as mechanics when checking mixed requests.
    (None, "2d", r"护航|(?:保护|护送)(?:一艘|一条)?货船|\b(?:escort (?:shooter|mission|a ship|freighter)|shooter escort)\b"),
    (None, "2d", r"翻牌配对|记忆翻牌|翻牌记忆|\b(?:memory match|concentration game)\b"),
    (None, "2d", r"打砖块|挡板弹球|\b(?:breakout|brick breaker)\b"),
)
NO_TEMPLATE = (r"(?:不要|不想|不需要|无需|别|不)(?:使用|用|套用|采用|复用)?(?:任何)?(?:内置|现成|已有)?的?(?:游戏)?模板(?!\s*[《「“【])|"
               r"(?:只|仅)(?:使用|用|复用|调用)(?:内置|现成|已有)?(?:游戏|《?潮痕防线》?的?(?:队员档案|波次预告|布防战场)?)?组件|"
               r"\b(?:without (?:a )?template|no templates?|components only)\b")
ORIGINAL = (r"从零|从头(?:写|开发|做|制作|创作)|"
            r"(?:我(?:自己)?的|我(?:自己|之前|刚才|以前|上次|已经)?(?:保存|创建|做|自建)的?|"
            r"(?:自存|自建|自定义|本地(?:保存)?)的?)(?:游戏)?模板|"
            r"(?:我的|我自己的)\s*[《「“【]|"
            r"\b(?:from scratch|my (?:saved )?template)\b")
# A request for an original game outranks a genre match, while an explicit
# template selection still wins. Original artwork alone does not change routes.
ORIGINAL_GAME = (
    r"(?:做成|做|制作|开发|设计|创作)\s*(?:一款|一个|款|个)?\s*(?:中文|英文|双语)?\s*原创(?=[、，,。.！!；;\s]|$)|"
    r"原创(?:的)?(?!美术|音[乐效]|角色|素材|剧情|故事|画面|画风|插画|背景|图标|配乐|关卡|剧本)"
    r"[^《》、，,。！？；;\n]{0,14}游戏|"
    r"\boriginal\s+(?!(?:art|music|characters?|story|assets?)\b)(?:[\w-]+\s+){0,4}game\b")
PICKED = re.compile(r"^以内置(模板|示例)《([^》\n]+)》（([a-z0-9_-]+)）为起点制作游戏。(?:\n|$)")
NEGATED = (r"(?:不要|不想|不需要|别用|别做|不用|不使用|不做|不含|无需|去掉|区别于|禁止|避免|"
           r"\b(?:avoid|no|without|unlike|do not|don't)\b)\s*[^，,。；;]{0,18}$")
SOURCE = re.compile(r"(?:基于|使用|选用|采用|套用|沿用|以|用|改造|改编|复用|复制|套|把|将|从|"
                    r"\b(?:use|using|remix|based on|adapt|copy)\b)\s*(?:这个|这款|the\s+)?"
                    r"(?:内置的?|官方的?|预设的?|built-in\s*)?(?:游戏)?(?:模板|示例|template)?\s*[：:]?\s*$", re.I)
REFERENCE = re.compile(r"(?:参考|借鉴|类似|只看|对比|像|只用.{0,6}配色|\b(?:like|inspired by|compare)\b)[^，。；]{0,14}$", re.I)
REFERENCE_ONLY = re.compile(
    r"^(?:作为?参考|为参考|(?:的\s*)?(?:(?:配|绘制|画|制作|添加|加|换|生成|做)(?:一张|一幅|张|一个)?(?:新的?)?)?"
    r"(?:美术|配色|画风|风格|色调|界面|图标|字体|按钮|封面|海报|音效|背景图|插画|插图|立绘|logo\b|ui\b))", re.I)
RENAMING = re.compile(r"(?:叫|叫做|名为|取名|命名为|标题是|标题为|\b(?:called|named|titled)\s*)$", re.I)
QUOTES = '《》「」“”‘’"【】'
TARGET = re.compile(
    r"(?:移植到|移植为|移植成|转成|改成|换成|做成|使用|采用|用|做|制作|开发)(?:一个|一款|个)?\s*"
    r"(godot|unity|unreal|cocos|ue[45]|2d|3d|二维|三维)(?![a-z])", re.I)


def skip_bundled_content(prompt, dimension):
    if re.search(ORIGINAL, prompt, re.I):
        return True
    for target in TARGET.finditer(prompt):
        if re.search(NEGATED, prompt[:target.start()], re.I):
            continue
        value = target[1].lower()
        if {"二维": "2d", "三维": "3d"}.get(value, value) != dimension:
            return True
    return False


def _skip_starter(prompt, dimension):
    return skip_bundled_content(prompt, dimension) or bool(re.search(NO_TEMPLATE, prompt, re.I))


@lru_cache(maxsize=1)
def _catalog():
    """Only bundled Web games are eligible for automatic installation."""
    games = {}
    for root, example in ((BUNDLED_STARTERS, False), (BUNDLED_EXAMPLES, True)):
        for path in sorted(root.glob("*/template.json")):
            if path.parent.name.startswith("."):
                continue
            try:
                record = read_bundled_manifest(path.parent, example=example)
            except (ValueError, OSError):
                continue
            if record.engine == "web":
                games[record.id] = record
    return games


@lru_cache(maxsize=1)
def _titles():
    aliases = {}
    for record in _catalog().values():
        for alias in (record.id, record.name, record.translations["en"].name):
            aliases.setdefault(alias.casefold(), set()).add(record.id)
    patterns = [rf"(?<![a-z0-9_]){re.escape(name)}(?![a-z0-9_])" if name.isascii() else re.escape(name)
                for name in sorted(aliases, key=len, reverse=True)]
    return aliases, re.compile("|".join(patterns) if patterns else "(?!)", re.I)


def _mentions(text, pattern):
    return any(not re.search(NEGATED, text[:match.start()], re.I) for match in re.finditer(pattern, text, re.I))


def _intent(prompt, dimension):
    """Keep named references separate from instructions to copy a template."""
    if _skip_starter(prompt, dimension):
        return None, set()
    # A creator's visible, explicit homepage selection resolves same-name candidates.
    choice = None
    if picked := PICKED.match(prompt.strip()):
        kind, title, identity = picked.groups()
        game = _catalog().get(identity)
        if (not game or game.name != title or game.dimension != dimension
                or (game.example is not None) != (kind == "示例")):
            return None, set()
        choice = identity
        prompt = prompt.strip()[picked.end():]
    aliases, titles = _titles()
    names, excluded, mechanics = set(), set(), set()
    for phrase in re.split(r"[，,。；;！!？?\n]", prompt):
        masked = list(phrase)
        previous_end = None
        for match in titles.finditer(phrase):
            left = phrase[:match.start()].rstrip().rstrip(QUOTES).rstrip()
            right = phrase[match.end():].lstrip().lstrip(QUOTES).lstrip()
            adjacent = previous_end is not None and not phrase[previous_end:match.start()].strip(QUOTES + " ")
            previous_end = match.end()
            explicit = (SOURCE.search(left) or match[0].lower().startswith("tpl_")
                        or re.search(r"(?:内置)?(?:模板|示例)\s*[：:]?$", left)
                        or names and (adjacent or re.search(r"(?:和|与|及|、|或|加上|结合|\+|\band\b|\bor\b)$", left, re.I))
                        or re.match(r"(?:为(?:模板|基础|原型)|模板|改造|换(?:成|个|皮)|做同款|template\b)", right, re.I))
            negative = (re.search(NEGATED, left, re.I) or REFERENCE.search(left)
                        or REFERENCE_ONLY.match(right) or RENAMING.search(left))
            if not (explicit or negative):
                continue
            ids = aliases[match[0].casefold()]
            if len(ids) > 1:
                if left.endswith("模板") or right.startswith("模板"):
                    ids = {key for key in ids if _catalog()[key].example is None}
                elif left.endswith("示例") or right.startswith("示例"):
                    ids = {key for key in ids if _catalog()[key].example is not None}
            masked[match.start():match.end()] = " " * len(match[0])
            if negative:
                excluded.update(ids)
            else:
                names.update(ids)
        phrase = "".join(masked)
        for identity, supported, pattern in ROUTES:
            if dimension == supported and _mentions(phrase, pattern):
                mechanics.add(identity)
    if choice:
        return (None if choice in excluded else choice), excluded
    # Resolve the shared genre once, after reading all clauses. A named source
    # takes precedence over placement mechanics requested for a remix.
    # Prefer the illustrated character roster for an anime defence game. A specific
    # build-towers mechanic or a named source still outranks a style preference.
    character_defence = (WIND in mechanics and TIDELINE not in excluded and _mentions(prompt, CHARACTER_STYLE)
                         and not _mentions(prompt, r"风机|水渠|建塔|造塔|建造防御塔|固定炮塔|\bbuild towers\b")
                         and not re.search(r"(?:不要|不用|不含|不想|无需|避免|没有|without|no ).{0,6}(?:干员|高低台|部署|operators?)", prompt, re.I))
    if WIND in mechanics and WIND not in names and (TIDELINE in names or _mentions(prompt, OPERATOR_PLACEMENT) or character_defence):
        mechanics.remove(WIND)
        mechanics.add(TIDELINE)
    if names:
        if len(names) != 1 or names & excluded:
            return None, excluded
        identity = next(iter(names))
        if _catalog()[identity].dimension != dimension or mechanics - names - excluded:
            return None, excluded
        return identity, excluded
    if _mentions(prompt, ORIGINAL_GAME):
        return None, excluded
    eligible = mechanics - excluded
    return (next(iter(eligible)) if len(eligible) == 1 else None), excluded


def match_template(prompt, dimension):
    return _intent(prompt, dimension)[0]


def named_remix(prompt, dimension):
    """A new project can begin with a named conversion even without a genre word."""
    if not re.match(r"^[把将]", prompt) or not re.search(r"改(?:成|为|编)|换(?:成|为)|做成", prompt):
        return False
    aliases, titles = _titles()
    selected = match_template(prompt, dimension)
    return bool(selected and any(
        selected in aliases[match[0].casefold()]
        and re.match(r"^(?:改(?:成|为|编)|换(?:成|为)|做成)", prompt[match.end():].lstrip(QUOTES + " "))
        for match in titles.finditer(prompt)))


# These cues suggest games to try. They never grant permission to copy a project.
SUGGESTIONS = {
    "tpl_000000001003": (r"纸飞机|纸翼|滑翔|驾驶飞机", r"气流|避开树|避障|航道|林道"),
    WIND: (r"水渠|风机|布防|造塔|建塔", r"守住|涌潮|波次|抵御|防守|守护"),
    TIDELINE: (r"干员|高低台|高台", r"阻挡|部署|朝向|对空|拦截"),
    "tpl_00000000100e": (r"滑动|滑到|滑行|冰面|滑冰", r"撞墙|撞到|碰到|墙边|才停|步数|旗子"),
}


def recommendations(prompt, dimension):
    if not prompt.strip() or _skip_starter(prompt, dimension):
        return []
    from .runtime.agent_delivery import game_contract
    if not game_contract(dict(engine="web", dimension=dimension, source="created"),
                         dict(mode="agent", creation_stage="deliver", prompt=prompt)):
        return []
    selected, excluded = _intent(prompt, dimension)
    ranked = []
    for game in _catalog().values():
        if game.dimension != dimension or game.id in excluded:
            continue
        cues = SUGGESTIONS.get(game.id, ())
        if game.id == selected:
            rank = 0
        elif game.name in prompt or game.translations["en"].name.casefold() in prompt.casefold():
            rank = 1
        elif cues and all(_mentions(prompt, pattern) for pattern in cues):
            rank = 2
        else:
            continue
        ranked.append((rank, game.id))
    return [{"id": identity, "name": _catalog()[identity].name, "matched": rank == 0,
             "example": _catalog()[identity].example is not None} for rank, identity in sorted(ranked)[:3]]


def verified_template(services, identity):
    example = not identity.startswith("tpl_")
    directory = (BUNDLED_EXAMPLES if example else services.templates.builtin_root) / identity
    record = read_bundled_manifest(directory, example=example)
    scenarios = bundled_scenarios(directory, record)
    return record, directory, scenarios


def _retry_original(store, project, run):
    """Retry a failed first request only on the unchanged original starter. Never reapply a template."""
    if (project.get("engine") != "web" or not project.get("initial_scaffold_revision")
            or run.get("mode") != "agent" or run.get("runtime") != "native" or not run.get("agent_game_gate")
            or run.get("creation_stage") != "deliver" or run.get("harness_id") != "default"):
        return None
    latest = store.run_index.latest_delivery(project["id"])
    if (not latest or latest.get("status") != "failed"
            or latest.get("admission_sequence") != run["admission_sequence"] - 1):
        return None
    old = store.find_run(latest["id"], include_events=False)
    if ((old.get("remix_route") or {}).get("kind") != "original"
            or not (old.get("game_production") or {}).get("creation_focus")
            or len(old.get("tasks", [])) != 1 or match_template(run["prompt"], project["dimension"]) is not None):
        return None
    task = old["tasks"][0]
    if (task.get("termination_reason") != "model_error" or task.get("steps") != 1 or task.get("artifacts")
            or (task.get("diagnostics") or {}).get("progress_calls")
            or store.game_revision(project["id"]) != project["initial_scaffold_revision"]):
        return None
    return dict(kind="original", reason="首次模型请求失败，工程仍是原始脚手架")


def select(services, project, run):
    if (project.get("source") != "created" or project.get("example_id") or project.get("template_source")
            or project.get("plugin_type") or not run.get("admission_sequence") or run.get("skill_ids")
            or run.get("team_id") or run.get("workflow") == "custom" or run.get("production_route") in {"html", "blender"}):
        return None
    store = services.storage
    if run["admission_sequence"] != 1:
        return _retry_original(store, project, run)
    initial = store.game_revision(project["id"])
    if initial != project.get("initial_scaffold_revision") and store.list_game_files(project["id"]):
        return None
    identity = match_template(run["prompt"], project["dimension"])
    if identity is None:
        return dict(kind="original", reason="没有同时匹配维度和核心玩法的内置模板")
    record, _, _ = verified_template(services, identity)
    return dict(kind="template", id=identity, name=record.name, revision=record.source.revision, initial_revision=initial,
                reason="核心操作和工程维度匹配")


def install(services, run):
    route = run.get("remix_route") or {}
    if route.get("kind") != "template" or route.get("installed"):
        return
    store, pid = services.storage, run["project_id"]
    with store._lock:
        record, directory, scenarios = verified_template(services, route["id"])
        revision = store.game_revision(pid)
        if record.source.revision != route["revision"] or revision not in {route["initial_revision"], route["revision"]}:
            run["remix_route"] = dict(kind="original", reason="准备期间工程或模板版本发生变化")
            return
        if revision != route["revision"]:
            source = {name: read_bundled_file(directory, name, file) for name, file in record.files.items()}
            initial = {name: store.game_file_digest(pid, name)[0] for name in store.list_game_files(pid)}
            if store.game_revision(pid) != route["initial_revision"]:
                raise FileConflictError("模板安装前工程发生变化")
            store.apply_game_changes(pid, [(name, data, initial.get(name)) for name, data in source.items()],
                                     [(name, sha) for name, sha in initial.items() if name not in source])
        version_id = "ver_" + hashlib.sha256(f"{run['id']}:template".encode()).hexdigest()[:12]
        version = store.history.capture(pid, kind="template", label=f"从模板开始：{record.name}", identity=version_id)
        store.baselines.install_template(pid, version, scenarios)
        run["project_baselines"] = store.baselines.list(pid)
        store.update_project(pid, template_source=dict(id=record.id, name=record.name, source_revision=record.source.revision,
            source_version_id=record.source.version_id, source_kind="builtin", source_engine=record.engine,
            source_dimension=record.dimension))
        services.refresh_preview(pid)
        route.update(installed=True, instructions=record.instructions)

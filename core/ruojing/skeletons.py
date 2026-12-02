"""Choose a bundled Web template from explicit mechanics and install it in a fresh workspace."""
import hashlib
import re

from .storage import FileConflictError
from .template_manifest import BUNDLED_EXAMPLES, bundled_scenarios, read_bundled_file, read_bundled_manifest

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
    ("tpl_00000000100d", "2d", r"塔防|\btower defen[cs]e\b"),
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
ORIGINAL = r"从零|不(?:要|用|使用)(?:任何)?模板|\b(?:from scratch|without (?:a )?template)\b"
NEGATED = r"(?:不要|不做|不含|无需|去掉|区别于|\b(?:avoid|no|without|unlike)\b)\s*[^，。；]{0,12}$"


def match_template(prompt, dimension):
    if re.search(ORIGINAL, prompt, re.I):
        return None
    matches = set()
    for phrase in re.split(r"[，,。；;！!？?\n]", prompt):
        for identity, supported, pattern in ROUTES:
            if dimension == supported and any(not re.search(NEGATED, phrase[:match.start()], re.I)
                                              for match in re.finditer(pattern, phrase, re.I)):
                matches.add(identity)
    return next(iter(matches)) if len(matches) == 1 else None


def verified_template(services, identity):
    example = not identity.startswith("tpl_")
    directory = (BUNDLED_EXAMPLES if example else services.templates.builtin_root) / identity
    record = read_bundled_manifest(directory, example=example)
    scenarios = bundled_scenarios(directory, record)
    return record, directory, scenarios


def select(services, project, run):
    if (project.get("source") != "created" or project.get("example_id") or project.get("template_source")
            or project.get("plugin_type") or run.get("admission_sequence") != 1 or run.get("skill_ids")
            or run.get("team_id") or run.get("workflow") == "custom" or run.get("production_route") in {"html", "blender"}):
        return None
    store = services.storage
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

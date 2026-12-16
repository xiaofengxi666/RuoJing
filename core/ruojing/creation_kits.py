"""Resolve first-turn Web component requests against the bundled catalog."""
import re
from pathlib import Path

from .skeletons import CHARACTER_STYLE, NEGATED, REFERENCE, TIDELINE, _mentions, skip_bundled_content


# Require a feature the component actually implements. Isolated theme words like
# "月亮", "海港" or "角色" are insufficient to add files to a game.
FEATURES = {
    "hero-profile": r"(?:英雄|伙伴)档案|(?:角色|英雄|伙伴)(?:养成|详情|升级面板)|\bhero profile\b",
    "battle-hud": r"技能栏|战斗状态栏|战斗\s*HUD|技能冷却栏|\bbattle HUD\b",
    "relic-draft": r"(?:祝福|遗物)(?:选择|三选一|3选1)|(?:三选一|3选1)(?:的)?(?:祝福|遗物)|\brelic draft\b",
    "relic-gallery": r"遗物图鉴|星航图鉴|收藏图鉴|\brelic gallery\b",
    "save-slots": r"存档槽|多槽存档|存档管理|\bsave slots\b",
    "daily-signin": r"七日签到|每日签到|签到奖励|\bdaily sign[- ]in\b",
    "voyage-map": r"分岔航线|航线地图|航海地图|\bvoyage map\b",
    "quest-board": r"任务追踪|委托板|任务面板|\bquest board\b",
    "scene-dialogue": r"剧情对话框|分支对话框|剧情对话组件|\bdialogue box\b",
    "travel-pack": r"随身背包|道具栏|背包(?:界面|系统)|\binventory panel\b",
    "pause-settings": r"暂停设置|声画设置|暂停菜单|\bpause settings\b",
    "tideline-crew": r"队员档案|干员档案|队员范围预览",
    "tideline-intel": r"波次预告|海兽敌情",
    "tideline-battle": r"布防战场组件",
}
OPT_OUT = re.compile(r"(?:不要|不想|不需要|不允许|不用|不使用|拒绝|避免|别|禁止|无需|不套用|不复用)"
                     r"(?:使用|用|安装|添加|套用|复用|调用|加载)?(?:任何|所有)?(?:内置|现成|已有|预制)?的?(?:游戏)?(?:组件|素材库)"
                     r"|\b(?:no|without) (?:built[- ]in )?components?\b", re.I)


def _catalog():
    from .game_components_api import CATALOG
    return {row["id"]: row for row in CATALOG if row["id"] in FEATURES and "web" in row["engines"]
            and row["preview"] and not row["dependencies"]}


def component_matches(prompt, dimension, template=None):
    if dimension != "2d" or skip_bundled_content(prompt, dimension) or OPT_OUT.search(prompt):
        return []
    from .runtime.agent_delivery import game_contract
    if not game_contract(dict(engine="web", dimension=dimension, source="created"),
                         dict(mode="agent", creation_stage="deliver", prompt=prompt)):
        return []
    catalog = _catalog()
    ranked = []
    roster = template == TIDELINE
    anime = _mentions(prompt, CHARACTER_STYLE)
    harbor_profile = _mentions(prompt, r"灯港|hero-profile|角色档案与养成|角色养成")
    profile = "tideline-crew" if roster and not harbor_profile else "hero-profile"
    for key, row in catalog.items():
        family = row["tags"][0]
        if any(re.search(NEGATED, prompt[:hit.start()], re.I) or REFERENCE.search(prompt[:hit.start()])
               for hit in re.finditer(family, prompt)):
            continue
        feature = FEATURES[key]
        if key == profile:
            feature += r"|角色档案"
        exact = rf"(?<![a-z0-9_-]){re.escape(key)}(?![a-z0-9_-])|{re.escape(row['name'])}"
        hits = list(re.finditer(rf"{exact}|{feature}", prompt, re.I))
        if any(re.search(NEGATED, prompt[:hit.start()], re.I) or REFERENCE.search(prompt[:hit.start()])
               or re.match(r"(?:的)?(?:配色|画风|风格|作参考|为参考)", prompt[hit.end():]) for hit in hits):
            continue
        explicit = any(re.fullmatch(exact, hit[0], re.I) for hit in hits)
        if key.startswith("tideline-") and not roster and not explicit and "潮痕防线" not in prompt:
            continue
        if not hits:
            if not (roster and anime and not harbor_profile and key == "tideline-crew"
                    and not re.search(r"不要.*档案|不加.*档案|只改|仅改", prompt)):
                continue
            rank, reason = 2, "与战场共用六名队员和朝向预览"
        else:
            rank, reason = (0 if explicit else 1), hits[0][0]
        # The full template already contains the battlefield and the wave viewer.
        if roster and key in {"tideline-battle", "tideline-intel"}:
            continue
        ranked.append((rank, hits[0].start() if hits else len(prompt),
                       dict(id=key, name=row["name"], version=row["version"], family=family, reason=reason)))
    return [item for _, _, item in sorted(ranked, key=lambda entry: entry[:2])[:3]]


def plan_components(project, run, route):
    options = run.get("runtime_settings") or {}
    if (not run.get("agent_game_gate") or run["runtime"] != "native" or run["harness_id"] != "default"
            or run.get("creation_stage") != "deliver" or project["engine"] != "web" or project.get("game_components")
            or run.get("purpose") == "verification" or run.get("attachments") or run.get("canvas") or run.get("project_baselines")
            or run.get("validation_brief") or run.get("iteration_feedback") or run.get("computer_use")
            or (run.get("context") or {}).get("canvas_graph") or options.get("staged_run_workspace")
            or run["game_production"].get("free_creation") or options.get("web_game_mind")
            or run.get("permission_mode") == "ask"):
        return
    items = component_matches(run["prompt"], project["dimension"], route.get("id"))
    if items:
        run["game_production"]["component_plan"] = dict(status="planned", items=items, template=route.get("id"))


def _bindings(store, pid, packages, roster):
    links, exports = [], []
    for item in packages:
        base = f"ruojing-components/{item['id']}/{item['version']}"
        preview = item["preview"]
        links.extend(f'<link rel="stylesheet" href="{base}/{path}">' for path in preview["stylesheets"])
        exports.append(f"export {{ {preview['mount']} }} from '../{base}/{preview['entry']}'")

    def edit(path, before, after):
        data, revision = store.read_game_bytes_snapshot(pid, path)
        if data.count(before.encode()) != 1:
            raise ValueError("没有唯一的组件挂载位置")
        return path, data.replace(before.encode(), after.encode()), revision

    writes = [edit("index.html", "</head>", "\n".join(links) + "\n</head>"),
              ("src/ruojing-ui.js", ("\n".join(exports) + "\n").encode(), None)]
    assets = Path(__file__).with_name("component_assets")
    ids = {item["id"] for item in packages}
    if {"hero-profile", "relic-draft", "battle-hud"} <= ids:
        writes.append(("src/harbor-journey.js", (assets / "harbor-journey.js").read_bytes(), None))
    if roster and "tideline-crew" in ids:
        source = assets / "crew-dialog.js"
        writes.append(("src/crew-dialog.js", source.read_bytes(), None))
        display = "if(next)displayMenu(next,s,settings,training,record,view.mapPreview)"
        path = "src/main.js"
        _, script, revision = edit(path, display, """if(next){
      displayMenu(next,s,settings,training,record,view.mapPreview)
      if(next==='pause')addCrewDialog($('content'), s, STAGES[s.stage].cap, (id,dir)=>{
        dialog('')
        if(sel)command()
        if(select(id,true))command({id,dir},point)
      })
    }""")
        writes.append((path, b"import { addCrewDialog } from './crew-dialog.js'\n" + script, revision))
    return writes


def install_components(store, project, run):
    policy = run["game_production"]
    plan = policy.get("component_plan")
    if not plan or plan["status"] != "planned":
        return
    route = run["remix_route"]
    pid = project["id"]
    expected = route["revision"] if route.get("installed") else project.get("initial_scaffold_revision")
    if not expected or route.get("id") != plan["template"] or plan["template"] and not route.get("installed"):
        plan.update(status="skipped", reason="开工版本已变化")
        return
    try:
        catalog = _catalog()
        packages = [catalog[item["id"]] for item in plan["items"]]
        if any(item["version"] != package["version"] for item, package in zip(plan["items"], packages)):
            raise ValueError("组件版本已变化")
        writes = _bindings(store, pid, packages, plan["template"] == TIDELINE)
        store.install_starter_components(pid, expected, packages, writes)
    except (KeyError, ValueError, OSError) as error:
        plan.update(status="skipped", reason=type(error).__name__)
        return
    plan.update(status="installed", entry="src/ruojing-ui.js",
                connected=["tideline-crew"] if any(path == "src/crew-dialog.js" for path, *_ in writes) else [])
    if any(path == "src/harbor-journey.js" for path, *_ in writes):
        plan["journey"] = "src/harbor-journey.js"
    policy.pop("art_direction", None)

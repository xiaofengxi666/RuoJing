"""What an expert is told: the system prompt, the producer's roster, the task brief and the recovery brief.
Text is assembled from the run snapshot and the frozen harness; nothing here changes a run."""
import json

from ..acceptance import contract_hash, contract_prompt
from ..capabilities import CAPABILITY_SPEC_MAP, CAPABILITY_SPECS, parse_mcp_capability
from ..capability_status import capability_is_available
from ..code_view import (load_project_map_notes, merge_project_map, render_project_map,
                         render_symbol_navigation, scan_project_map)
from ..conversations import conversation_prompt
from ..iteration import iteration_prompt
from ..library import context_prompt, planning_skill_prompt
from ..llm import SYSTEM_CACHE_SPLIT
from ..project_memory import memory_prompt
from ..project_rules import task_context
from ..quality import quality_prompt
from ..skill_context import mcp_load_hint
from ..tools.builtin import format_notes
from .agent_delivery import game_contract
from .failures import brief as failure_brief
from .handoff import task_handoff
from .handoff_review import handoff_advice
from .inbox import note_targets_task, steering_text
from . import maker_scope
from .harness import ENGINE_ROLES, role_guide
from .production_routes import route_allows_tool, route_prompt
from .computer_use import BLENDER_INSTRUCTIONS, COMPUTER_INSTRUCTIONS, computer_use_instructions
from .creation_policy import AGENT_PROMPT, assignable_experts, generation_allows_tool, generation_prompt, selected_roles
from .roles import shared_prompt
from .routing import AUTO_PLANNING
from .scheduler import optional_skip
from .workflows import CAPABILITY_LABELS

ASSET_KIND_LABEL = {"image": "图片", "model": "3D 模型", "audio": "音频", "file": "资料"}
PROGRESS_LIMIT = 400  # 非直接上游的已完成任务只给摘要
NOTES_IN_BRIEF = 20
CODE_MAP_ROLES = frozenset({"web_engineer", "godot_engineer", "engine_engineer", "dsl_engineer",
                            "vfx_engineer", "motion_designer", "agent"})


def _baseline_line(item):
    scenario = item["scenario"]
    title = f'- {scenario["name"]}（{scenario["device"]}）'
    steps = scenario.get("steps", [])
    if item.get("source") != "template":
        return title
    areas = [(step.get("expect") or {}).get("area") for step in steps]
    heading = "关键操作与部分状态断言"
    if "controls" not in areas:
        if "ending" not in areas:
            return title
        last = {area: index for index, area in enumerate(areas) if area in {"progress", "ending", "restart"}}
        steps = [steps[index] for index in sorted(last.values())]
        heading = "末段操作与状态断言"
    route = []
    for step in steps:
        action = step["action"]
        target = step.get("key") if action == "key" else step.get("selector")
        token = "+".join([*step.get("hold", []), target or action])
        if step.get("duration_ms"):
            token += f'/{step["duration_ms"]}ms'
        expected = step.get("expect") or {}
        if expected.get("source") == "state" and expected.get("operator") == "equals":
            value = json.dumps(expected.get("value"), ensure_ascii=False)
            token += f'[{expected["path"]}={value}]'
        if len("→".join([*route, token])) > 240:
            route.append("…")
            break
        route.append(token)
    return f"{title} {heading}：" + "→".join(route)


def system_prompt(team, role, project: dict, run: dict | None = None, *, task: dict | None = None,
                  planning_focus: str = "", ctx=None) -> str:
    # 稳定前缀：通用规范、角色定义与引擎指南放最前，便于跨任务/跨步命中 Prompt Cache。
    harness = team._harness(run)
    free = role.id == "agent" and ((run or {}).get("game_production") or {}).get("free_creation")
    plan = (run or {}).get("maker_plan") if role.id == "agent" else None
    scoped = plan and plan["scope"] != "game"
    bundled_focus = False
    if harness is not None and role.id != "agent":
        role = harness.roles[role.id]
    stable = ([role.prompt] if role.id == "agent" else
              [harness.shared_md if harness is not None else shared_prompt(), f"# 你的角色：{role.title}\n{role.prompt}"])
    if (scoped or free and run["game_production"].get("autonomous")) and role.prompt == AGENT_PROMPT:
        from .web_creation import AUTONOMOUS_ROLE
        stable = [AUTONOMOUS_ROLE]
    if (run or {}).get("computer_use") == "computer" and role.id == "agent":
        stable = [COMPUTER_INSTRUCTIONS]
    elif role.id in ENGINE_ROLES or role.id == "agent":
        guide = (harness.guide(project["engine"], project["dimension"]) if harness is not None
                 else team.services.engine_for(project).guide(project["dimension"]))
        bundled_focus = (role.id == "agent" and ((run or {}).get("game_production") or {}).get("creation_focus")
                         and (harness is None or harness.id == "default"
                              and guide == team.services.engine_for(project).guide(project["dimension"])))
        if bundled_focus and not free:
            from .web_creation import creation_guide
            guide = creation_guide(guide, silent=run["game_production"].get("silent", False))
        if (scoped and (harness is None or harness.id == "default"
                        and guide == team.services.engine_for(project).guide(project["dimension"]))):
            guide = maker_scope.engine_guide(guide, plan["scope"])
        if not (bundled_focus and free):
            stable.append(role_guide(guide, project["engine"], project["dimension"], role.id))
    dynamic = [f"# 当前项目\n名称：{project['name']}\n引擎：{project['engine']}\n维度：{project['dimension'].upper()}\n"
               f"描述：{project.get('description') or '无'}"]
    kit = ((run or {}).get("game_production") or {}).get("component_plan")
    if not (run or {}).get("computer_use") and (components := game_components_prompt(project, kit)):
        dynamic.append(components)
    query = f"{task['title']}\n{task['instructions']}" if task else (run or {}).get("prompt", "")
    if role.id == "producer":
        query = planning_focus or query
        dynamic.append(roster(team, project, run, query=query))
        cap_lines = [
            f"- {spec['id']}（{spec['label']}，默认专家：{', '.join(spec['roles'])}，工具：{', '.join(spec['tools'][:3])}）："
            f"{'已配置' if team._capability_available(spec['id']) else '未配置'}"
            for spec in CAPABILITY_SPECS
        ]
        mcp_caps = ((run or {}).get("context") or {}).get("mcp_capabilities") or {}
        for cid, meta in mcp_caps.items():
            if not meta.get("enabled"):
                continue
            owners = ", ".join(meta["roles"]) if meta.get("roles") else "全部专家"
            status = "已配置（本项目可用）" if meta.get("workspace_enabled") else "已启用（本项目未开启共享 MCP）"
            cap_lines.append(f"- {cid}（MCP · {meta['name']}，适用专家：{owners}，工具：mcp_list_tools, mcp_call_tool）：{status}")
        dynamic.append("# 外部能力配置（不代表服务健康）\n" + "\n".join(cap_lines) +
            "\n只为确实需要外部服务的任务填写 requires_capabilities。非必需资产可设 optional=true，"
            "必须写明 fallback 让下游继续；必需成果、实现和验收不能标可选。程序化绘图、Three.js 建模与 WebAudio 不依赖生成服务。")
        from ..capability_status import planning_status
        dynamic.append(planning_status(team.services))
        checks = ((run or {}).get("context") or {}).get("capability_checks", [])
        if fallback := [item for item in checks if item["status"] == "fallback"]:
            dynamic.append("# 本次可选能力的替代方案\n对以下用途直接安排替代方案，勿将原能力列为必需依赖。\n" +
                           "\n".join(f"- {item['source']} · {item['label']}。{item['message']} 使用{item['fallback']}。"
                                     for item in fallback))
    if run:
        if project["engine"] == "godot" and run.get("permission_mode") == "full":
            workdir = team.services.storage.game_dir(run["project_id"])
            dynamic.append(f"本轮 Godot 制作的工作目录为 {workdir}。主机命令请使用此目录内的相对路径，"
                           "让脚本、资源和导出包一起通过本轮校验。")
        if run.get("team_fusion"):
            dynamic.append("# 专家团混合模式\n领导模型负责规划与独立验收，执行模型负责具体制作和自测。"
                           "任务说明须明确文件范围、接口、产出和验收方法，尽量复用现有成果。"
                           "验收须读取当前源码和实际检查证据，不以执行者的文字总结代替验证。")
        if run.get("computer_use") == "blender":
            route_text = BLENDER_INSTRUCTIONS
        elif run.get("computer_use") == "computer":
            route_text = computer_use_instructions(run)
        else:
            route_text = route_prompt(run.get("production_route", "auto"))
        if role.id == "agent":
            route_text = route_text.replace("modeler 建模专家", "你").replace("网页工程师", "你").replace("建模师", "智能体")
        dynamic.append(route_text)
        if not run.get("computer_use"):
            dynamic.append(generation_prompt(run.get("generation_options")))
        if role.id == "producer" and selected_roles(run) is not None:
            dynamic.append("# 本次专家选择\n仅使用用户勾选的专家，不追加未选择的制作或验收角色。"
                           "未选 QA 或体验官时，由制作角色自行检查并说明未进行独立验收。")
        if run.get("requested_mode") == "auto" and role.id == "producer":
            dynamic.append(AUTO_PLANNING)
        if run.get("goal_mode"):
            dynamic.append("# 目标模式（Goal Mode）\n本次运行以最终目标为导向持续推进。请严格对照目标与验收标准自检、修复，直到所有目标条件全部达成。")
        dynamic.append(attachments_prompt(run.get("attachments") or []))
        if not scoped and not (free and (run["game_production"].get("game_mind_draft") or run["game_production"].get("autonomous"))):
            dynamic.append(contract_prompt(run.get("acceptance")))
        if baselines := run.get("project_baselines"):
            dynamic.append("# 项目回归基线\n本轮交付前由系统重放，创作者可在版本历史中更换。\n" + "\n".join(
                _baseline_line(item) for item in baselines))
        if (remix := run.get("remix_route", {})).get("installed"):
            dynamic.append(f"# 已复制的玩法骨架\n「{remix['name']}」已在当前工程。先读取并运行游戏。"
                           "用原本的输入、状态与布局接口原地改造。按题材重做标题、配色和局内主体素材，"
                           "保留未经用户要求变更的规则和回归断言。\n" + remix.get("instructions", ""))
        if (production := run.get("production")) and not run.get("character_stage"):
            scope = (run.get("acceptance") or {}).get("scope")
            full_game = scope == "game"
            if scope is None and project.get("source") == "created":
                full_game = (project["engine"] != "web" or bool(run.get("game_production"))
                             or game_contract(project, {**run, "mode": "agent"}) is not None)
            full_game = (full_game and run.get("creation_stage") not in {"prototype", "refine"}
                         and not (run.get("validation_brief") or run.get("iteration_feedback")))
            if scoped:
                dynamic.append(maker_scope.brief(plan))
            elif free and run["game_production"].get("autonomous"):
                from . import requirement_rules
                from .web_creation import AUTONOMOUS_BRIEF
                dynamic.append(AUTONOMOUS_BRIEF)
                if forecast := requirement_rules.design_brief(run):
                    dynamic.append(forecast)
                if rules := run["game_production"].get("play_rules"):
                    if guidance := requirement_rules.brief(rules):
                        dynamic.append(guidance)
                if decision := run["game_production"].get("free_decision"):
                    dynamic.append("试玩时留意" + decision["focus"] + "。若为逐回合游戏，双端可用相同 seed，"
                                   "桌面从开始到重开走一条完整按键路线，结算步截图，保留实际回合计数和胜负状态。"
                                   "有余量时系统试走简化路线，仅供设计参考。")
            elif free and run["game_production"].get("game_mind_draft"):
                from .mind_draft import draft_brief
                dynamic.append(draft_brief(run["game_production"]))
            elif free and run["game_production"].get("game_mind"):
                from .web_creation import mind_brief
                policy = run["game_production"]
                dynamic.append(mind_brief(silent=policy["silent"], prompt=run.get("prompt", ""),
                                          art_guidance=policy.get("game_mind_art_guidance") is True))
            elif free:
                from .web_creation import free_brief
                dynamic.append(free_brief(silent=run["game_production"]["silent"]))
            else:
                dynamic.append(quality_prompt(production, full_game=full_game and not bundled_focus))
            # GameMind gets these aggregates in its own project preload.
            # Free creation skips the full production prompt and that preload.
            if (free and not run["game_production"].get("game_mind")
                    and (lessons := run["game_production"].get("player_lessons"))
                    and team.services.settings.get("memory.enabled", True)
                    and team.services.workspaces.get(project["id"])["policy"].get("shared_memory")):
                from ..game_production import player_lessons_prompt
                dynamic.append(player_lessons_prompt(lessons))
            if not free and full_game and (policy := run.get("game_production")):
                from ..game_production import production_prompt
                if policy.get("creation_focus") and role.id == "agent":
                    from .web_creation import craft_brief
                    dynamic.append(craft_brief(silent=policy["silent"], reuse=bool(kit and kit["status"] == "installed")))
                dynamic.append(production_prompt(policy))
                if policy.get("play_rules") and role.id == "agent":
                    from .requirement_rules import active
                    if active(run):
                        dynamic.append("交稿后若境将按题面指定的按键、按钮和观测字段核对双端主路线与必测反例。"
                                       "请为补测留出工具步数和试玩页数，其他成品要求仍须完成。")
        if not run.get("character_stage") and not run.get("computer_use"):
            dynamic.append(iteration_prompt(run))
        deferred_mcp = (run.get("runtime_settings") or {}).get("deferred_mcp_tools") is True
        reference = task_context(run, (task or {}).get("id"))
        if free:
            from .web_creation import mind_prompt_context
            reference = mind_prompt_context(reference, run, task)
        elif scoped:
            from .web_creation import filter_auto_skills
            reference = filter_auto_skills(reference, run, task,
                                           omit={"game-modeling", "game-art", "game-qa"} if plan["scope"] == "prototype" else None)
        elif (bundled_focus and project["dimension"] == "2d"
              and (run.get("generation_options") or {}).get("model3d") is False):
            from .web_creation import filter_auto_skills
            reference = filter_auto_skills(reference, run, task, omit={"game-modeling"})
        dynamic.append(context_prompt(reference, role.id, query=query,
                                      skill_ids=(task or {}).get("skill_ids") or None,
                                      generation_options=run.get("generation_options"), deferred_mcp_tools=deferred_mcp))
        if canvas_graph := run.get("context", {}).get("canvas_graph"):
            from ..tools.canvas import canvas_catalog_prompt
            scope = task or {}
            node_ids = scope.get("canvas_node_ids") or ()
            if role.id == "producer" and not planning_focus and run.get("canvas_plan"):
                node_ids = (run.get("canvas") or {}).get("node_ids") or ()
            canvas_query = "\n".join([query, *scope.get("owned_files", []), *scope.get("required_artifacts", [])])
            dynamic.append(canvas_catalog_prompt(canvas_graph, role=role.id, query=canvas_query,
                                                 fallback=run.get("prompt", ""), node_ids=node_ids, ctx=ctx))
        dynamic.append(memory_prompt(run.get("context", {}).get("project_memories", [])))
        if manifest := run.get("context", {}).get("memory_manifest"):
            dynamic.append(manifest)
        if role.id == "producer" and any(m["kind"] == "decision" for m in run.get("context", {}).get("project_memories", [])):
            dynamic.append("用户要改动历史决定时，核对引用它的任务、文件和验收项。在计划中说明为何涉及这些岗位、"
                           "哪些原试玩场景应在当前版本重跑，并在相应任务填写 decision_ids，使用当前决定编号。"
                           "归并自其他决定的记录提供历史依据。仍适用的部分沿用原约定。")
        dynamic.append(conversation_prompt(run.get("context", {}).get("conversation")))
        if profile := run.get("context", {}).get("team"):
            dynamic.append(f"# 自定义专家团：{profile['name']}\n{profile['description']}\n"
                           f"协作要求：{profile['instructions']}\n"
                           "只向以下成员分配任务：" + ", ".join(member["role"] for member in profile["members"]))
            if team_caps := profile.get("capabilities"):
                cap_state = run.get("context", {}).get("capabilities") or {}
                mcp_caps = run.get("context", {}).get("mcp_capabilities") or {}
                options = run.get("generation_options") or {}
                cap_lines = ["# 团队融合的外部 API 能力"]
                for cid in team_caps:
                    if spec := CAPABILITY_SPEC_MAP.get(cid):
                        tools = "、".join(spec["tools"])
                        owners = "、".join(spec["roles"])
                        if options.get(cid) is False:
                            state = f"本次已被用户关闭，请改用降级方案：{spec['fallback']}"
                        elif cap_state.get(cid, team._capability_available(cid)):
                            state = f"已配置，可由负责专家（{owners}）调用 {tools} 产出真实资产"
                        else:
                            state = f"未配置，请明确说明缺口或采用降级方案：{spec['fallback']}"
                        cap_lines.append(f"- {spec['label']}（{cid}）：{state}。")
                    elif (parsed := parse_mcp_capability(cid)) is not None:
                        server_id, tool = parsed
                        meta = mcp_caps.get(f"mcp:{server_id}")
                        name = meta["name"] if meta else server_id
                        label = f"MCP · {name}/{tool}" if tool else f"MCP · {name}"
                        owners = "、".join(meta["roles"]) if meta and meta.get("roles") else "团队成员"
                        call_hint = (
                            f'先用 mcp_list_tools(server_id="{server_id}") 查看参数，再调用 mcp_call_tool(server_id="{server_id}", name="{tool}")'
                            if tool else f'用 mcp_list_tools(server_id="{server_id}") 与 mcp_call_tool(server_id="{server_id}", ...) 调用'
                        )
                        if deferred_mcp:
                            call_hint = mcp_load_hint(server_id, tool)
                        if capability_is_available(cap_state, cid):
                            state = f"已配置且本项目可用，可由授权专家（{owners}）{call_hint}"
                        elif meta and meta.get("enabled") and not meta.get("workspace_enabled"):
                            state = "已在「我的扩展」启用，但当前项目工作空间未开启共享 MCP，请说明缺口或采用内置降级方案"
                        else:
                            state = "未在「我的扩展 → MCP 服务」配置或未启用，请说明缺口或采用内置降级方案"
                        cap_lines.append(f"- {label}（{cid}）：{state}。")
                dynamic.append("\n".join(cap_lines))
            member = next((member for member in profile["members"] if member["role"] == role.id), None)
            if member and member["instructions"]:
                dynamic.append("# 本团队对你的补充要求\n" + member["instructions"])
    head = "\n\n".join(p for p in stable if p)
    tail = "\n\n".join(p for p in dynamic if p)
    return f"{head}{SYSTEM_CACHE_SPLIT}{tail}" if head and tail else (head or tail)


def game_components_prompt(project: dict, plan=None) -> str:
    components = project.get("game_components", [])
    if not components:
        return ""
    if plan and plan.get("status") == "installed":
        lines = ["# 已为本作组合的组件",
                 "index.html 已引入样式。从 src/ruojing-ui.js 具名导入挂载函数。给容器明确宽高，切场景时 destroy()。"
                 "以真实游戏状态驱动 update，绑定回调让选择影响玩法。沿用组件笔触、光色和层级，按题材改造内容。"
                 "安装只代表文件就绪。双端实机操作并截图核对，说明未使用项。按需查源码，跳过大图样式和清单正文。"]
        if plan.get("journey"):
            lines.append("组合入口 src/harbor-journey.js 导出 mountHarborJourney(root,{profile,draft,battleOptions})，"
                         "已串好选人、祝福和技能栏。battleOptions(hero,relicId) 返回战斗参数及 onCast，"
                         "用实例的 state() 读取阶段、heroId、relicId。接入本作实际玩法与结算。")
        for item in components:
            if item["id"] in plan["connected"]:
                lines.append("队员档案已在暂停菜单连接战场选人和朝向。保留 #crew-profile 和 src/crew-dialog.js 接口，复测选人后部署。")
            else:
                lines.append(f"{item['name']} · {item['id']} · " + "，".join(item["interfaces"]) + "。" + item["agent_instructions"])
        return "\n".join(lines)
    lines = ["# 已安装游戏组件\n以下组件源码已放入当前工程。开始制作前阅读对应清单与源码，复用其公开接口，并遵守引擎兼容要求。"]
    for component in components:
        files = ", ".join(item.get("path", "") for item in component.get("files", []) if item.get("path"))
        effects = ", ".join(component.get("effect_asset_ids", [])) or "无"
        lines.append(
            f"## {component.get('name', component.get('id', '组件'))} v{component.get('version', '?')}\n"
            f"组件 ID：{component.get('id', '')}\n兼容引擎：{', '.join(component.get('engines', []))}\n"
            f"依赖组件：{', '.join(component.get('dependencies', [])) or '无'}\n"
            f"清单：{component.get('manifest_path', '')}\n源码：{files or '见组件清单'}\n"
            f"关联特效资产 ID：{effects}\n{component.get('agent_instructions', '')}"
        )
    return "\n\n".join(lines)


def roster(team, project: dict, run: dict | None, *, query: str | None = None) -> str:
    """The producer's assignable experts, generated from the loaded roles, the engine and the custom team."""
    state = run or {}
    context = state.get("context", {})
    route = state.get("production_route", "auto")
    experts = assignable_experts(team._roles(run), project["engine"], route,
                                 expert_roles=state.get("expert_roles"), profile=context.get("team"))
    lines = []
    for expert in experts:
        tools = [tool for tool in expert.tools if route_allows_tool(route, tool)
                 and generation_allows_tool(state.get("generation_options"), tool)]
        lines.append(f"- {expert.id}（{expert.name}·{expert.title}）：{expert.description}\n  可用工具：{', '.join(tools)}")
    roster = (f"# 可用专家（role id）\n本项目引擎为 {project['engine']}，只能把任务分配给以下专家：\n"
              + "\n".join(lines))
    role_ids = [expert.id for expert in experts]
    if query is None:
        query = state.get("prompt", "")
    if methods := planning_skill_prompt(context, role_ids, query, generation_options=state.get("generation_options")):
        roster += "\n\n" + methods
    if "modeler" in role_ids:
        roster += "\n\n" + team.services.animation_pipeline_status()
    return roster


def task_brief(team, run: dict, task: dict) -> str:
    by_id = {t["id"]: t for t in run["tasks"]}
    upstream = [by_id[d] for d in task["depends_on"] if d in by_id]
    text = [f"# 任务：{task['title']}\n{task['instructions']}", f"# 用户原始需求\n{run['prompt']}"]
    if run.get("approved_review_hash"):
        from .tuning_review import impact_brief
        if impact := impact_brief(team._ctx(run, task["id"], task["role"]), run):
            text.append(impact)
    if task.get("skill_ids"):
        text.append("本任务选定的制作方法：" + "、".join(task["skill_ids"]) + "。按需方法通过 use_skill 读取。")
    if run.get("handoff_reviews") and (advice := handoff_advice(team.services.storage, run, task)):
        text.append("# 制作人交接复核\n接入前先读取引用的两份当前文件，核对冲突。"
                    "按本任务权限落实可行的取舍，在交付中说明采用值和复验输入。"
                    "若需其他岗位决定，用团队笔记交接。以下引文与建议供核对，最终由 QA 独立验收。\n"
                    + json.dumps(advice, ensure_ascii=False))
    if history := task.get("review_history"):
        previous = history[-1]
        text.append(f"# 第 {len(history)} 轮成果修改\n用户修改意见：{previous['feedback']}\n"
                    f"上一版交付说明：{previous['result'][:4000]}\n"
                    f"上一版产物：{', '.join(previous['artifacts'][:30])}\n"
                    "在已有成果上按意见修改，完成后说明本轮改动，交由用户再次确认。")
    for skill in run.get("context", {}).get("skills", []):
        if not skill.get("input_values") or (skill["roles"] and task["role"] not in skill["roles"]):
            continue
        if task.get("skill_ids") and skill["id"] not in task["skill_ids"]:
            continue
        fields = [{"参数": field["label"], "值": skill["input_values"][field["key"]]} for field in skill["parameters"]
                  if field["key"] in skill["input_values"]]
        text.append(f"# 用户填写的技能参数 · {skill['name']} v{skill['version']}\n" + json.dumps(fields, ensure_ascii=False))
    for item in run.get("steering", []):
        if item.get("attachments") and item.get("target_task_id") and task["id"] in item.get("tasks", []):
            text.append(steering_text(item))
    if task.get("failure_ids") and (evidence := failure_brief(run, task)):
        text.append(evidence)
    if (task.get("role") in CODE_MAP_ROLES
            and (task.get("recovery_round") or task.get("failure_ids") or task.get("review_history") or run.get("goal_mode"))):
        try:
            root = team.services.storage.game_dir(run["project_id"])
            skeleton = scan_project_map(root)
            if skeleton["symbol_count"] > 0:
                saved = load_project_map_notes(team.services.storage, run["project_id"], run["id"]) if run.get("id") else {}
                if code_map := render_project_map(merge_project_map(skeleton, saved)):
                    text.append(code_map)
                nav_query = "\n".join(filter(None, [task.get("instructions") or "", evidence if task.get("failure_ids") else ""]))
                if sym_nav := render_symbol_navigation(root, nav_query, project_map=skeleton):
                    text.append(sym_nav)
        except (OSError, ValueError):
            pass
    if task.get("required_artifacts"):
        text.append("# 必须存在的产出文件\n" + "\n".join(task["required_artifacts"]))
    if task.get("owned_files"):
        text.append("# 本任务负责修改的文件\n" + "\n".join(task["owned_files"]))
    if task.get("visual_obligations"):
        text.append("# 视觉问题逐项复验\n历史问题不会因新报告未提及而消失。重跑下列原场景，"
                    "review_playtest 会按相同设备、场景和截图标签逐项确认修复；修改验收清单也不会自动清除问题。\n"
                    + json.dumps(task["visual_obligations"], ensure_ascii=False))
    if run["plan_summary"]:
        text.append(f"# 制作方案\n{run['plan_summary']}")
    if upstream:
        root = team.services.storage.game_dir(run["project_id"])
        has_evidence = any(t.get(key) for t in upstream for key in ("engine_checks", "qa", "experience", "peer_review_report"))
        revision = team.services.storage.game_revision(run["project_id"]) if has_evidence else ""
        acceptance_hash = contract_hash(run["acceptance"]) if run.get("acceptance") else None
        text.append("# 上游任务成果\n" + "\n\n".join(
            task_handoff(t, team._roles(run)[t['role']].name, root, revision, acceptance_hash)
            for t in upstream))
    skipped = [t for t in run["tasks"] if optional_skip(t) and not t.get("superseded")]
    if skipped:
        text.append("# 已跳过的可选能力\n" + "\n".join(f"- {t['title']}：{t['result']}" for t in skipped))
    if run["mode"] == "team":
        # 非直接上游的已完成任务也给摘要，避免只看到依赖链上的一小部分。
        others = [t for t in team._active_tasks(run)
                  if t["status"] == "completed" and t["id"] not in task["depends_on"]]
        if others:
            text.append("# 团队其他已完成工作\n" + "\n".join(
                f"- {team._roles(run)[t['role']].name}·{t['title']}：{t['result'][:PROGRESS_LIMIT]}"
                + (f"（产出：{', '.join(t['artifacts'][:10])}）" if t["artifacts"] else "") for t in others))
        notes = run.get("notes", [])[-NOTES_IN_BRIEF:]
        directed = bool((run.get("runtime_settings") or {}).get("directed_team_notes"))
        note_guidance = ("\n工作中用 read_notes 查看并行同伴的最新笔记。确定了其他专家需要遵守的文件归属、接口、"
                         "数值或风格，或遇到会影响他人的问题时，用 post_note 记录。重要决定附上 files 和 criterion_ids。"
                         "实际采用已有决定时，用 handoff 引用 decision_ids，写明用在哪个关卡或文件、如何验收。")
        if directed:
            note_guidance += ("\n若某条约定、决定或问题需要特定并行或下游同伴立即关注，可在 post_note 填写 "
                              "mention_task_ids 或 mention_roles，系统会在对方下一步边界自动送达并唤醒等待中的任务。")
        text.append("# 团队笔记\n" + (format_notes(notes, team._roles(run), run["id"]) if notes else "暂无。") + note_guidance)
        if directed:
            targeted = [item for item in run.get("notes", []) if note_targets_task(item, task["id"], task["role"])]
            if targeted:
                text.append("# 发给本任务的定向团队笔记\n" + format_notes(targeted[-NOTES_IN_BRIEF:], team._roles(run), run["id"]))
            status_labels = {"running": "运行中", "pending": "等待中", "waiting_for_user": "等待确认"}
            peers = [item for item in team._active_tasks(run)
                     if item["id"] != task["id"] and item["status"] in status_labels]
            if peers:
                roles = team._roles(run)
                text.append("# 当前可定向通知的同伴任务\n" + "\n".join(
                    f"- `{item['id']}`（{roles[item['role']].name if item['role'] in roles else item['role']} `{item['role']}` · "
                    f"{status_labels[item['status']]}）：{item['title']}" for item in peers))
        if task.get("decision_ids"):
            text.append("本任务需核对的历史决定：" + "、".join(task["decision_ids"]))
    return "\n\n".join(text)


def replan_brief(team, run: dict, project: dict, done: list[str]) -> str:
    lines = []
    for t in team._active_tasks(run):
        line = f"- [{t['status']}] {t['id']}（{t['role']}）{t['title']}"
        if t["status"] == "completed":
            line += f"：{t['result'][:PROGRESS_LIMIT]}"
        else:
            line += f"\n  未完成原因：{t['error'] or t['termination_reason'] or t['status']}"
            if t["result"]:
                line += f"\n  已有进展：{t['result'][:PROGRESS_LIMIT]}"
        if t["artifacts"]:
            line += f"\n  产出：{', '.join(t['artifacts'][:20])}"
        if verdict := t.get("qa"):
            line += f"\n  测试结论：{'通过' if verdict['passed'] else '未通过'}；{verdict['summary']}"
        lines.append(line)
    text = [f"用户需求：{run['prompt']}",
            f"项目：{project['name']}（引擎 {project['engine']}，{project['dimension'].upper()}）",
            f"原制作方案：{run['plan_summary']}", "# 本次运行的任务现状\n" + "\n".join(lines)]
    if run.get("notes"):
        text.append("# 团队笔记\n" + format_notes(run["notes"][-NOTES_IN_BRIEF:], team._roles(run), run["id"]))
    if evidence := failure_brief(run):
        text.append(evidence)
    text.append("# 请重新规划\n部分任务没有完成。请分析原因后调用 submit_plan 提交补救计划：\n"
                "- 只为未完成的部分新增任务，使用新的任务 id，不要重做已完成的工作；工程文件和资产都会保留。\n"
                f"- 可以依赖已完成的任务：{', '.join(done) or '无'}；不能依赖未成功的任务，需要时新建替代任务。\n"
                "- 因步数耗尽或缺少产出而未完成的任务，拆成更小的任务，并要求先检查现有文件、在其基础上继续。\n"
                "- 因模型或服务故障失败的任务可以按原要求重试；被跳过的下游任务需要重新安排。\n"
                "- 系统会自动补上覆盖全部新任务的最终 QA。")
    return "\n\n".join(text)


def attachments_prompt(items: list[dict]) -> str:
    if not items:
        return ""
    lines = ["# 用户附件", "用户随需求附上了以下资料，请结合需求使用，不要忽略："]
    for item in items:
        if item["kind"] == "asset":
            origin = "用户上传" if item.get("source") == "upload" else "项目已有产物"
            if sheet := item.get("pixel_effect"):
                usage = item.get("effect_usage") or "按本次需求确定播放事件、位置和生命周期"
                playback = "循环" if sheet.get("loop") else "单次"
                lines.append(f"- 待接入的特效「{sheet.get('name') or item['name']}」"
                             f"（{sheet.get('effect_id', '')}，{playback}），asset_id={item['ref']}。用途：{usage}。")
            elif item.get("asset_kind") == "image":
                lines.append(f"- 附图「{item['name']}」（{origin}），请用 view_image 查看，asset_id={item['ref']}。")
            else:
                lines.append(f"- 资产 {item['ref']}「{item['name']}」（{ASSET_KIND_LABEL.get(item.get('asset_kind'), '资料')}，{origin}）")
        elif item.get("name", "").lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".gif")):
            lines.append(f"- 工程内附图「{item['name']}」，请用 view_image 查看，path={item['ref']}。")
        else:
            lines.append(f"- 工程文件 {item['ref']}")
    lines.append("其他资产可用 list_assets 查看，3D 资产可用 import_asset 导入工程；工程文件用 read_file 查看。")
    if any(item.get("pixel_effect") for item in items):
        lines.append("接入游戏时，用 import_asset 将指定特效及同名动画 JSON 导入工程。保留帧数据和来源，按帧率、锚点和循环设置播放。"
                     "像素图集使用近邻过滤，平滑图集使用线性过滤，按游戏镜头和场景设定位置与大小。"
                     "把播放绑定到实际玩法事件，确保导出的游戏能从本地资源播放。试玩时实际触发该事件，核对画面和触发时机。")
    return "\n".join(lines)

"""Choose acceptance gates, game probes and creation policies before a run is queued."""
from typing import TYPE_CHECKING
import re
from ..capabilities import BROWSER_ENGINES
from .adapters import CLI_RUNTIMES
from .agent_delivery import GAMEPLAY_PROCEDURE, continues_game, game_contract
from ..game_production import TYPES as PRODUCTION_MEDIA
from .creation_policy import role_enabled
from .web_creation import focus_web_creation
from .maker_scope import increment_contract, select_plan

if TYPE_CHECKING:
    from .team import Team


def configure_production(team: "Team", project: dict, run: dict, *, production, runtime_settings,
                         routes, review_plan, require_visual_review, tuning_review, verification) -> None:
    from ..quality_routes import choice_instructions

    pid, prompt, mode = run["project_id"], run["prompt"], run["mode"]
    runtime, context = run["runtime"], run["context"]
    production_route, generation_options = run["production_route"], run["generation_options"]
    goal_mode, creation_stage, canvas_plan = run["goal_mode"], run.get("creation_stage"), run.get("canvas_plan")
    if mode == "team":
        run["acceptance_version"] = 1
        # 计划确认：制作人提交计划后暂停，等用户批准或提出修改意见再执行；目标模式下自动持续执行。
        run["review_plan"] = bool(review_plan) and not bool(goal_mode)
    elif contract := game_contract(project, run, team.services.storage):
        if routes and "relation" in routes:
            gameplay = next(item for item in contract["criteria"] if item["method"] == "playtest")
            gameplay["procedure"] = GAMEPLAY_PROCEDURE + choice_instructions(routes)
        run.update(agent_game_gate=1, acceptance=contract)
    if plan := select_plan(project, run, require_visual=require_visual_review):
        run["maker_plan"] = plan
        if plan["scope"] != "game":
            run["acceptance"] = increment_contract(plan, prompt)
    run["runtime_settings"] = runtime_settings
    run["steering"] = []
    run.update(runtime_version=1, phase="plan", resume_count=0, session_usage={}, recovery={"replans": 0, "fixes": 0})
    if project["engine"] in BROWSER_ENGINES and not run.get("computer_use"):
        run["production"] = production
        if mode == "team" and role_enabled(run, "playtester"):
            run["playtest_version"] = 1
    if run.get("agent_game_gate") or (mode == "team" and creation_stage == "deliver" and not canvas_plan
            and game_contract(project, {**run, "mode": "agent"})):
        from .production_routes import route_allows_tool
        capabilities = {key: team._capability_available(key) for key in PRODUCTION_MEDIA}
        if (generation_options or {}).get("image") is False or not route_allows_tool(production_route, "generate_image"):
            capabilities["image"] = False
        silent = bool(re.search(r"静音游戏|(?:不要|无需|不需要)(?:任何)?(?:声音|音频|音乐和音效)|无声(?:游戏|版本)|"
                                r"\b(?:silent game|no audio|without sound)\b", prompt, re.I))
        prior_probe = None
        resume_free = False
        if run.get("agent_game_gate") and continues_game(prompt):
            previous = team.services.storage.run_index.latest_delivery(pid)
            if previous:
                old = team.services.storage.find_run(previous["id"], include_events=False)
                silent = old.get("game_production", {}).get("silent", silent)
                prior_probe = old.get("game_production", {}).get("decision_probe")
                resume_free = bool(old.get("game_production", {}).get("autonomous"))
                if not routes or "relation" not in routes:
                    routes = old.get("game_production", {}).get("choice_routes", routes)
        run["game_production"] = dict(version=1, mode=mode, gates=production["gates"],
                                      capabilities=capabilities, silent=silent)
        if require_visual_review:
            run["game_production"]["auto_visual_review"] = True
        if (not verification and context.get("workspace", {}).get("policy", {}).get("shared_memory")
                and team.services.settings.get("memory.enabled", True)):
            from ..design_memory import player_lessons
            if lessons := player_lessons(team.services.storage.root.parent, prompt):
                run["game_production"]["player_lessons"] = lessons
        if run.get("agent_game_gate") and runtime == "native":
            if (runtime_settings.get("web_player_observer") is True and mode == "agent"
                    and project["engine"] == "web" and not verification and not run.get("computer_use")):
                run["game_production"]["player_observer"] = True
            run["game_production"]["decision_recheck"] = runtime_settings.get("web_decision_recheck", True)
            if runtime_settings.get("web_decision_probe", True) and run["game_production"]["decision_recheck"]:
                run["game_production"]["difficulty_probe"] = True
            if runtime_settings.get("web_playtest_polish", True):
                run["game_production"]["playtest_polish"] = True
                if runtime_settings.get("web_delivery_polish", True):
                    run["game_production"]["delivery_polish"] = True
        if routes:
            run["game_production"]["choice_routes"] = routes
        elif run.get("agent_game_gate") and runtime == "native" and runtime_settings.get("web_decision_probe", True):
            from ..level_transfer import production_probe
            if probe := production_probe(prompt, prior_probe, runtime_settings.get("web_level_transfer", True)):
                run["game_production"]["decision_probe"] = probe
        if (run.get("agent_game_gate") and runtime == "native" and runtime_settings.get("web_decision_probe", True)
                and (routes and not routes.get("delivery_routes") or run["game_production"].get("decision_probe"))):
            run["game_production"]["strategy_search"] = True
        from ..skeletons import select
        route = None if tuning_review else select(team.services, project, run)
        mind = runtime_settings.get("web_game_mind") is True
        resume_free = (resume_free and not mind and runtime_settings.get("web_free_creation") is True
                       and not run.get("skill_ids") and run.get("production_route") in {"auto", "engine"})
        if route or resume_free:
            if route:
                run["remix_route"] = route
            if (runtime in CLI_RUNTIMES and run.get("agent_game_gate") and creation_stage == "deliver"
                    and project["dimension"] == "2d" and not verification and not routes
                    and not run.get("project_baselines") and not run.get("attachments") and not run.get("canvas")
                    and not context.get("canvas_graph") and run.get("harness_id") == "default"):
                from .requirement_rules import freeze
                freeze(run, explicit_only=True)
            if focus_web_creation(project, run, resume_free=resume_free):
                free = (runtime_settings.get("web_free_creation") is True and not require_visual_review
                        and not run.get("goal_mode") and not runtime_settings.get("agent_goal_loop"))
                if ((mind or free) and run.get("quality") == "high"
                        and not verification and not run.get("computer_use") and not run.get("validation_brief")
                        and not run.get("iteration_feedback")):
                    run["game_production"].update(creation_focus=True, free_creation=True)
                    if mind:
                        run["game_production"].update(
                            game_mind=True, auto_visual_review=True,
                            game_mind_motion=runtime_settings.get("web_game_mind_motion") is True,
                            game_mind_art_guidance=runtime_settings.get("web_game_mind_art_guidance") is True,
                            game_mind_preview_guidance=runtime_settings.get("web_game_mind_preview_guidance", True))
                        if (runtime_settings.get("web_game_mind_draft") is True
                                and not run["game_production"].get("component_plan")
                                and not run["game_production"].get("decision_probe")
                                and not run.get("goal_mode")
                                and not any((run.get("generation_options") or {}).get(k) for k in ("image", "model3d"))):
                            run["game_production"]["game_mind_draft"] = True
                            run["game_production"]["game_mind_handoff"] = runtime_settings.get("web_game_mind_handoff") is True
                        if (context.get("workspace", {}).get("policy", {}).get("shared_memory")
                                and team.services.settings.get("memory.enabled", True)):
                            run["game_production"]["shared_design_experiments"] = True
                    else:
                        from .web_creation import autonomous_delivery
                        autonomous_delivery(run)
                elif runtime_settings.get("web_creation_focus") is True:
                    run["game_production"]["creation_focus"] = True
                    if (runtime_settings.get("web_art_direction") and not verification and not run.get("computer_use")
                            and not run.get("validation_brief") and not run.get("iteration_feedback")):
                        run["game_production"]["art_direction"] = True
            if route and run["admission_sequence"] == 1:
                from ..creation_kits import plan_components
                plan_components(project, run, route)

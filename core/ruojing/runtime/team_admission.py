"""Check team capabilities and freeze the production profile and run context."""
from typing import TYPE_CHECKING
from ..acceptance import fallback_contract
from ..capabilities import BROWSER_ENGINES
from ..storage import safe_join
from .capability_preflight import check_capabilities, check_skill_recipients, declared_capabilities
from .workflows import direct_plan, engine_plan, workflow_plan as _workflow_plan
from .creation_policy import assignable_experts, constrain_plan, creator_role
from .team_steering import MAX_ATTACHMENTS

if TYPE_CHECKING:
    from .team import Team


def check_run_capabilities(team: "Team", project, scope, harness, profile, workspace, skills):
    entries = declared_capabilities(skills, profile)
    if not entries and not skills:
        return []
    engine, mode, route = project["engine"], scope["mode"], scope["production_route"]
    if mode == "agent":
        roles = [creator_role(harness.roles, engine)]
    elif mode == "expert":
        role = harness.roles.get(scope["role"])
        roles = [role] if role else []
    else:
        roles = assignable_experts(harness.roles, engine, route, expert_roles=scope.get("expert_roles"), profile=profile)
        workflow = scope["workflow"]
        plan = None
        if scope.get("canvas_plan"):
            plan = scope["canvas_plan"]
        elif workflow == "custom" and scope["workflow_steps"]:
            plan = _workflow_plan(project, "能力检查", scope["workflow_steps"], route)
        elif workflow == "default" and route == "engine":
            plan = engine_plan(project, "能力检查")
        elif engine == "web" and workflow == "direct":
            plan = direct_plan(project, "能力检查", presentation=False, production_route=route)
        if plan:
            # Explicit workflows can hand a task to a different selected maker.
            plan = constrain_plan(plan, scope, harness.roles, engine)
            participants = {harness.roles[task["role"]].id_for_engine(engine) for task in plan["tasks"]
                            if task["role"] in harness.roles}
            participants.add("qa")
            if (plan.get("acceptance") or fallback_contract("能力检查", engine)).get("web_coverage"):
                participants.add("playtester")
            roles = [role for role in roles if role.id in participants]
        elif "producer" in harness.roles:
            roles.insert(0, harness.roles["producer"])
    checks = check_capabilities(team.services, entries, roles, options=scope.get("generation_options"),
                                 route=route, runtime=scope.get("runtime", "native"), workspace=workspace)
    if not any(check.status == "blocked" for check in checks):
        check_skill_recipients(skills, roles)
    return checks


def attachments(team: "Team", pid: str, items: list[dict]) -> list[dict]:
    """校验用户附上的资产与工程文件，冻结为运行快照（名称、类型），供各专家的系统提示引用。"""
    storage = team.services.storage
    resolved, seen = [], set()
    for item in items[:MAX_ATTACHMENTS]:
        usage = item.get("effect_usage")
        if item["kind"] == "asset":
            try:
                asset = storage.get_asset(pid, item["ref"])
            except KeyError:
                raise ValueError(f"附件资产不存在：{item['ref']}") from None
            entry = dict(kind="asset", ref=asset["id"], name=asset["name"], asset_kind=asset["kind"], source=asset["source"])
            if asset["kind"] == "image":
                entry.update(url=asset["url"], preview_url=asset.get("preview_url"))
            sheet = asset.get("meta", {}).get("pixel_effect")
            if isinstance(sheet, dict) and sheet.get("format") == "pixelfx-spritesheet":
                entry["pixel_effect"] = {key: sheet[key] for key in (
                    "effect_id", "name", "dimension", "style", "frames", "fps", "loop", "reference_effect_id"
                ) if key in sheet}
        else:
            root = storage.game_dir(pid).resolve()
            path = safe_join(root, item["ref"])
            if not path.is_file():
                raise ValueError(f"附件文件不存在：{item['ref']}")
            entry = dict(kind="file", ref=path.relative_to(root).as_posix(), name=path.name)
        if usage:
            if "pixel_effect" not in entry:
                raise ValueError("只有特效图集可以填写播放用途")
            entry["effect_usage"] = usage
        if (entry["kind"], entry["ref"]) not in seen:
            seen.add((entry["kind"], entry["ref"]))
            resolved.append(entry)
    return resolved


def team_profile(team: "Team", project: dict, team_id, *, mode, workflow, development_team, production_route):
    if team_id and mode != "team":
        raise ValueError("自定义专家团只能用于专家团协作模式")
    if development_team is not None:
        # A development trial freezes a validated preset without installing it globally.
        # Recovery continues to use context.team, just like an installed team's snapshot.
        from ..capabilities import TeamInput
        if team_id or mode != "team" or workflow == "direct":
            raise ValueError("开发预设试运行须使用独立的专家团流程")
        definition = TeamInput.model_validate({key: value for key, value in development_team.items()
                                               if key in TeamInput.model_fields})
        if definition.engine != project["engine"] or not definition.enabled:
            raise ValueError("试运行专家预设未启用或与项目引擎不匹配")
        profile = dict(definition.model_dump(exclude={"expected_version"}), id=development_team["id"],
                       version=development_team["version"], updated_at=development_team["updated_at"])
        team_id = profile["id"]
    else:
        profile = team.services.library.team_snapshot(team_id, project["engine"]) if team_id else None
    if profile and production_route in {"html", "blender"}:
        required = "web_engineer" if production_route == "html" else "modeler"
        if required not in {member["role"] for member in profile["members"]}:
            raise ValueError(f"所选制作方式需要专家团包含 {required}")
    if profile and project["engine"] in BROWSER_ENGINES and not any(m["role"] == "playtester" for m in profile["members"]):
        profile = {**profile, "members": [*profile["members"], {"role": "playtester", "instructions": ""}]}
    return profile, team_id


def run_context(team: "Team", project: dict, prompt: str, *, mode, role, harness, production_route, profile,
                expert_roles, skill_ids, selected_skill_ids, skill_inputs, knowledge_enabled,
                game_wiki_enabled, game_wiki_revision) -> dict:
    pid = project["id"]
    team_roles = None
    if mode == "team":
        experts = assignable_experts(harness.roles, project["engine"], production_route, expert_roles=expert_roles, profile=profile)
        team_roles = ["producer", *(expert.id for expert in experts)]
    team_skills = profile.pop("market_skills", []) if profile else []
    team_presets = (profile or {}).get("skill_presets", ())
    context = team.services.context_snapshot(project, prompt, skill_ids, team_roles=team_roles,
                                             role=role if mode == "expert" else None, knowledge_enabled=knowledge_enabled,
                                             team_skills=team_skills, team_presets=team_presets)
    if knowledge_enabled:
        context["task_rules"] = {}
    from ..tools.canvas import freeze_canvas_snapshot
    if canvas_graph := freeze_canvas_snapshot(team.services.storage, pid):
        context["canvas_graph"] = canvas_graph
    context["game_wiki_enabled"] = knowledge_enabled if game_wiki_enabled is None else game_wiki_enabled
    if game_wiki_revision is not None:
        from ..knowledge_remote import _sha
        if not context["game_wiki_enabled"]:
            raise ValueError("指定云端 Wiki 版本时需要启用云端 Wiki")
        context["game_wiki_revision"] = _sha(game_wiki_revision).lower()
    elif not context["game_wiki_enabled"]:
        context["game_wiki_revision"] = None
    if skill_inputs:
        from ..skill_parameters import bind_skill_inputs
        bind_skill_inputs(context, selected_skill_ids, skill_inputs)
    if mode == "agent":
        for key in ("skills", "skill_catalog", "knowledge", "knowledge_catalog", "knowledge_index"):
            for item in context.get(key, []):
                if item.get("roles"):
                    item["roles"] = [*item["roles"], "agent"]
    if profile:
        context["team"] = profile
        if selected_skill_ids:
            context["requested_skill_ids"] = sorted(selected_skill_ids)
    return context

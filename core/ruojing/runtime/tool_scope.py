"""Tool permissions, discovery and per-request visibility shared by runtime adapters."""
from typing import NamedTuple

from ..library import catalog_for, indexed_knowledge_for, knowledge_for
from . import task_continuity
from . import maker_scope, requirement_rules
from .creation_policy import expert_generation_tools, generation_allows_tool
from .production_routes import route_allows_tool
from .roles import Role
from .tools import ToolContext, ToolRegistry


def has_free_walk(ctx):
    """A plan alone should not trigger a playtest of the starter game."""
    if not (ctx.state.get("game_production") or {}).get("autonomous"):
        return False
    from ..mind_playthrough import FILE
    changed = {c["path"] for c in ctx.state.get("file_changes", ()) if not c.get("deleted")}
    return FILE in changed and any(path.lower().endswith((".js", ".mjs", ".html")) for path in changed)


class VerificationScope(NamedTuple):
    tools: frozenset[str]
    reason: str

    def notice(self, specs, *, hint=None):
        """Name only checks that survived the role, capabilities and request filters."""
        shown = {spec["function"]["name"] for spec in specs or ()}
        checks = [name for name in ("engine_validate", "engine_run", "play_game", "review_playtest",
                                    "check_production_quality", "check_game_rules", "check_model_delivery",
                                    "compare_player_strategies", "read_runtime_errors") if name in shown]
        options = hint or ("可用 " + "、".join(checks) + " 补齐缺项。" if checks else "")
        return f"本轮仅验证。{self.reason}，已禁用写入，无需查找写工具。{options}无法核实时如实报告。"


def verification_scope(execution: dict, state: dict) -> VerificationScope | None:
    """Keep the read-only ceiling and its explanation together, including after resume."""
    recheck = execution.get("candidate_recheck")
    verifying = execution.get("budget_phase") == "verify"
    shortfall = execution.get("mind_verify_only") if not execution.get("steering_seen") else None
    if not (recheck or verifying or shortfall):
        return None

    from ..verification import TOOLS
    from ..tools.playtest import PLAYTEST_PAGE_LIMIT, used_playtest_pages

    allowed = TOOLS
    pages = PLAYTEST_PAGE_LIMIT - used_playtest_pages(state)
    if recheck:
        reason = "本版修复次数已用完"
    elif verifying:
        reason = "验证阶段需要保留当前版本"
    else:
        allowed = allowed | {"check_production_quality"}
        reason = f"{shortfall}不足以支持改版后的双端复验"
    if pages < 2 or len(state.get("strategy_comparisons", ())) >= 2:
        allowed = allowed - {"compare_player_strategies"}
    if pages <= 0:
        allowed = allowed - {"play_game"}
        reason = f"{reason}，试玩页数已用完" if recheck or verifying else "试玩页数已用完，无法复验改动"
    return VerificationScope(allowed, reason)


def _role_tools(role, registry, ctx):
    """Start with the role and the features available in this task."""
    names = set(registry.names())
    allowed = [name for name in role.tools if name not in {"discover_tools", "inspect_run_status", *task_continuity.TOOLS}]
    policy = ctx.state.get("game_production") or {}

    def include(*candidates):
        allowed.extend(name for name in candidates if name in names and name not in allowed)

    if (role.id == "agent" and ctx.state.get("single_agent") and ctx.state.get("agent_game_gate")
            and policy.get("decision_probe") and not policy.get("choice_routes") and "play_game" in allowed
            and "probe_game_decision" in names):
        allowed.append("probe_game_decision")
    if "search_files" in allowed:
        include("goto_definition", "goto_references")
    if ctx.publish_execution_plan is not None and "update_execution_plan" in names:
        allowed.append("update_execution_plan")
    include(*expert_generation_tools(role, ctx.state.get("generation_options")))
    if ctx.permission_mode == "full" and role.id != "producer":
        from .permissions import HOST_TOOLS
        include(*sorted(HOST_TOOLS))
    if ctx.state.get("character_stage"):
        include("submit_character_stage", "view_image", "generate_image", "ask_user", "inspect_character_avatar",
                "export_character_avatar", "export_character_motion")
    include("read_tool_output")
    if ctx.task_continuity_enabled:
        include(*task_continuity.TOOLS)
    if ctx.session_feature("inspect_run_status") and "inspect_run_status" in names:
        allowed.append("inspect_run_status")
    # 有任务的运行（含单专家）共享团队笔记，笔记会沉淀进项目记忆；规划阶段没有笔记。
    if "team_notes" in ctx.state:
        include("read_notes", "post_note")
    # 有按需目录，或预先选定的 Skill 附带资料时，才提供 use_skill。
    pinned_refs = any(item.get("references") and (not item["roles"] or role.id in item["roles"]) for item in ctx.state.get("skills", []))
    if "use_skill" in names and "use_skill" not in allowed and (catalog_for(ctx.state, role.id) or pinned_refs):
        allowed.append("use_skill")
    if knowledge_for(ctx.state, role.id) or indexed_knowledge_for(ctx.state, role.id):
        include("search_knowledge", "read_knowledge")
    if ctx.state.get("canvas_graph"):
        include("read_canvas")
    if ctx.state.get("game_wiki_enabled") and ctx.state.get("game_wiki_revision"):
        include("search_game_wiki")
    else:
        allowed = [name for name in allowed if name not in {"search_game_wiki", "search_godot_wiki"}]
    return allowed


def _restrict_tools(allowed, role, ctx, registry, settings):
    """Apply project routes and explicit task ceilings before allowing delegation."""
    library = getattr(ctx.services, "library", None)
    blender_enabled = library and library.blender_rt()["enabled"]
    if ctx.state.get("computer_use") == "computer":
        scope = ctx.state.get("computer_use_scope")
        blender_enabled = blender_enabled and (scope["blender"] if scope else not ctx.state.get("computer_use_app"))
    if ctx.state.get("computer_use") == "computer" and blender_enabled:
        from .computer_use import BLENDER_TOOLS
        allowed.extend(name for name in sorted(BLENDER_TOOLS) if name not in allowed)
    from ..tools.builtin import available_mcps
    if library and available_mcps(ctx):
        allowed.extend(["mcp_list_tools", "mcp_call_tool"])
    # Blender 实时通道在「扩展」中启用后才下发给角色。指定其他应用时，
    # 即使 Blender 已启用，也不能把它混入本次应用操作的工具范围。
    if not blender_enabled:
        allowed = [name for name in allowed if not name.startswith("blender_rt_")]
    allowed = [name for name in allowed
               if route_allows_tool(ctx.state.get("production_route", "auto"), name)
               and (name != "save_production_contract" or ctx.project["engine"] == "web")
               and generation_allows_tool(ctx.state.get("generation_options"), name)]
    # 画布节点可以收窄 MCP 授权：空列表表示本任务不授权 MCP，mcp:服务/工具 限定到具体工具。
    if (task_tools := ctx.state.get("task_tools")) is not None:
        from ..mcp_apps import canvas_allowlist
        allow = canvas_allowlist(task_tools)
        ctx.state["mcp_allowlist"] = allow
        if not allow:
            allowed = [name for name in allowed if not name.startswith("mcp_")]
    if ctx.state.get("peer_review_target"):
        from .peer_review import REVIEW_TOOLS
        allowed = [name for name in allowed if name in {*REVIEW_TOOLS, "read_tool_output"}]
    if ctx.tool_ceiling is not None:
        if ctx.state.get("slot_repair") and role.id == "godot_engineer":
            allowed.append("try_slot_candidate")
        allowed = [name for name in allowed if name in ctx.tool_ceiling]
    ctx.delegation_tools = frozenset(allowed)
    if (ctx.delegate_task is not None and not ctx.subagent_id and not ctx.state.get("peer_review_target")
            and ctx.verification_revision is None
            and (ctx.tool_ceiling is None or "delegate_task" in ctx.tool_ceiling)
            and int(settings.get("max_subagents", 0)) > 0 and "delegate_task" in registry.names()):
        allowed.append("delegate_task")
    if ctx.state.get("tool_profile") == "dsl_repair":
        excluded = {"prepare_sprite", "list_assets", "import_asset", "engine_export", "delete_file", "delegate_task"}
        allowed = [name for name in allowed if name not in excluded]
        ctx.delegation_tools = frozenset(allowed)
    return allowed


class ToolScope:
    def __init__(self, role: Role, registry: ToolRegistry, ctx: ToolContext, stop_tools: frozenset[str], *,
                 settings: dict | None = None):
        self.registry = registry
        self.ctx = ctx
        if settings is None:
            settings = ctx.state.get("runtime_settings") or ctx.services.settings.section("agent")
        allowed = _role_tools(role, registry, ctx)
        self.allowed_tools = _restrict_tools(allowed, role, ctx, registry, settings)
        policy = ctx.state.get("game_production") or {}
        from ..tools.discovery import OPTIONAL
        self.optional_tools = OPTIONAL.intersection(self.allowed_tools) - stop_tools
        self.deferred_mcp = "mcp_call_tool" in self.allowed_tools and ctx.deferred_mcp_tools_enabled
        if self.deferred_mcp:
            self.optional_tools = self.optional_tools - {"mcp_call_tool"}
        # A generic discovery preference must not replace a more specific creation profile.
        focused = (policy.get("creation_focus") and role.id == "agent" and not ctx.subagent_id
                   and ctx.state.get("single_agent") and not self.deferred_mcp)
        self.scoped_maker = bool(ctx.state.get("maker_plan") and not ctx.state.get("agent_game_gate")
                                 and role.id == "agent"
                                 and ctx.state.get("single_agent") and not ctx.subagent_id
                                 and ctx.tool_ceiling is None and ctx.verification_revision is None
                                 and not ctx.state.get("peer_review_target") and not ctx.state.get("character_stage")
                                 and (not ctx.harness or ctx.harness.id == "default"))
        self.compact_creation = bool(focused and ctx.tool_ceiling is None and ctx.verification_revision is None
                                     and (not ctx.harness or ctx.harness.id == "default"))
        self.free_creation = bool(policy.get("free_creation") and role.id == "agent" and not ctx.subagent_id
                                  and ctx.state.get("single_agent"))
        if self.scoped_maker:
            self.optional_tools = frozenset(self.allowed_tools) - maker_scope.CORE_TOOLS - stop_tools
        elif self.free_creation and not self.deferred_mcp:
            from .web_creation import FREE_TOOLS
            self.optional_tools = frozenset(self.allowed_tools) - FREE_TOOLS - stop_tools
        elif focused:
            from .web_creation import DEFERRED
            self.optional_tools = DEFERRED.intersection(self.allowed_tools) - stop_tools
        # A craft specialist's own tools are frequent on their stage. Restricted tasks keep their explicit schemas.
        if ((focused or self.free_creation or self.scoped_maker or settings.get("on_demand_tools") is True)
                and self.optional_tools and "discover_tools" in registry.names()
                and ctx.tool_ceiling is None and ctx.verification_revision is None and not ctx.state.get("peer_review_target")
                and not ctx.state.get("character_stage") and role.id not in {"modeler", "artist"}):
            self.allowed_tools.append("discover_tools")

    def reset_discovery(self, execution: dict) -> None:
        if "loaded_tools" in self.ctx.state:
            self.ctx.state["loaded_tools"] = []
        if "mcp_promotions" in self.ctx.state:
            self.ctx.state["mcp_promotions"] = {}
        execution.pop("presented_mcp", None)
        if "presented_tools" in execution and "discover_tools" in self.allowed_tools:
            execution["presented_tools"] = [name for name in execution["presented_tools"]
                                            if name not in self.optional_tools]

    def starter_discovery(self, execution: dict, stop_tools: frozenset[str], *, enable=True) -> None:
        if not execution.get("starter_focus"):
            return
        if not enable:
            from ..tools.discovery import OPTIONAL
            self.optional_tools &= OPTIONAL
            if execution.pop("starter_loader_added", False):
                self.allowed_tools = [name for name in self.allowed_tools if name != "discover_tools"]
            return
        if (self.ctx.tool_ceiling is not None or self.ctx.verification_revision is not None
                or self.deferred_mcp or "discover_tools" not in self.registry.names()):
            return
        from .starter_context import REPAIR_TOOLS
        if "discover_tools" not in self.allowed_tools:
            self.allowed_tools.append("discover_tools")
            execution["starter_loader_added"] = True
        self.optional_tools = frozenset(self.allowed_tools) - REPAIR_TOOLS - stop_tools
        if execution.get("starter_walk", {}).get("puzzle"):
            self.optional_tools -= {"check_game_rules"}

    def enter_budget_phase(self, phase: str, execution: dict, stop_tools: frozenset[str]) -> None:
        from ..verification import TOOLS as VERIFICATION_TOOLS
        if phase == "verify":
            self.starter_discovery(execution, stop_tools, enable=False)
            self._build_permissions = self.ctx.tool_ceiling, self.allowed_tools, self.optional_tools
            self.ctx.tool_ceiling = (VERIFICATION_TOOLS if self.ctx.tool_ceiling is None
                                     else self.ctx.tool_ceiling & VERIFICATION_TOOLS)
            self.allowed_tools = [name for name in self.allowed_tools if name in self.ctx.tool_ceiling]
            self.optional_tools = frozenset()
        elif phase == "repair" and hasattr(self, "_build_permissions"):
            self.ctx.tool_ceiling, self.allowed_tools, self.optional_tools = self._build_permissions
            del self._build_permissions
            self.starter_discovery(execution, stop_tools)

    def specs(self, allowed: list[str], execution: dict, *, directed_team_notes: bool) -> list[dict]:
        specs = self.registry.specs(allowed, guides=self.ctx.harness.tool_guides if self.ctx.harness else None,
                                    ctx=self.ctx)
        if not directed_team_notes:
            for spec in specs:
                if spec["function"]["name"] == "post_note":
                    props = spec["function"].get("parameters", {}).get("properties")
                    if isinstance(props, dict):
                        props.pop("mention_task_ids", None)
                        props.pop("mention_roles", None)
        if self.deferred_mcp:
            if self.ctx.state.get("mcp_promotions"):
                from ..tools.builtin import available_mcps
                from ..tools.mcp_discovery import prune_promotions
                prune_promotions(self.ctx, available_mcps(self.ctx))
            if not self.ctx.state.get("mcp_promotions"):
                specs = [spec for spec in specs if spec["function"]["name"] != "mcp_call_tool"]
        if "discover_tools" not in allowed:
            return specs
        from .permissions import fingerprint
        optional = {spec["function"]["name"]: spec["function"] for spec in specs
                    if spec["function"]["name"] in self.optional_tools}
        digest = fingerprint(optional)
        if self.ctx.state.get("tool_catalog_hash") != digest:
            self.ctx.state.update(tool_catalog_hash=digest, loaded_tools=[])
        loaded = self.ctx.state.get("loaded_tools", ())
        if self.scoped_maker and (self.ctx.state.get("file_changes") or self.ctx.state.get("playtests")):
            loaded = maker_scope.CHECK_TOOLS.union(loaded)
        elif self.scoped_maker and self.ctx.state.get("execution_plan"):
            # An explicit plan can call for a pre-change baseline check.
            loaded = {"engine_validate", "engine_run"}.union(loaded)
        elif self.free_creation and (execution.get("free_preview_seen") or execution.get("mind_draft_done")):
            from .web_creation import DELIVERY_TOOLS
            delivery = DELIVERY_TOOLS
            if (self.ctx.state.get("game_production") or {}).get("autonomous"):
                delivery = delivery - {"save_production_contract"}
            loaded = delivery.union(loaded)
        elif self.free_creation and (execution.get("mind_opening") or execution.get("candidate_revision")
                                     or has_free_walk(self.ctx) or requirement_rules.ready(self.ctx.state)):
            loaded = {"engine_validate", "engine_run"}.union(loaded)
        catalog = {name: spec["description"].split("\n", 1)[0] for name, spec in optional.items()}
        self.ctx.state["discoverable_tools"] = catalog
        visible = [spec for spec in specs if spec["function"]["name"] not in catalog or spec["function"]["name"] in loaded]
        loader = next(spec["function"] for spec in visible if spec["function"]["name"] == "discover_tools")
        if catalog:
            loader["description"] += " 当前目录：" + "、".join(catalog)
        else:
            visible = [spec for spec in visible if spec["function"] is not loader]
        if self.compact_creation or self.scoped_maker:
            from .web_creation import compact_tool_guides
            autonomous = (self.ctx.state.get("game_production") or {}).get("autonomous")
            defer_play = ((self.scoped_maker or autonomous) and "play_game" not in loaded and bool(catalog))
            if compact_tool_guides(visible, self.ctx.harness.tool_guides if self.ctx.harness else {},
                                   defer_play=defer_play):
                catalog["play_game"] = "音频检测 audio_check、录制 record、预设 visual_setup、单文件 standalone 完整参数"
        return visible

    def present(self, tools: list[dict], execution: dict) -> None:
        verifying = execution.get("budget_phase") == "verify"
        if verifying:
            # Verification can narrow a single request even without tool discovery.
            execution["verification_tools_step"] = execution["step"]
        if verifying or self._read_focus(execution) or "discover_tools" in self.allowed_tools or self.deferred_mcp:
            execution["presented_tools"] = [spec["function"]["name"] for spec in tools]
        if "discover_tools" in self.allowed_tools:
            execution["presented_catalog_hash"] = self.ctx.state.get("tool_catalog_hash")
        if self.deferred_mcp:
            execution["presented_mcp"] = dict(self.ctx.state.get("mcp_promotions", {}))

    @staticmethod
    def _read_focus(execution: dict) -> bool:
        return "read_focus_step" in execution and execution["read_focus_step"] == execution.get("step")

    def call_scope(self, allowed: list[str], execution: dict) -> list[str]:
        verifying = (execution.get("budget_phase") == "verify" and "verification_tools_step" in execution
                     and execution["verification_tools_step"] == execution.get("step"))
        if not verifying and not self._read_focus(execution) and "discover_tools" not in self.allowed_tools and not self.deferred_mcp:
            return allowed
        # A model may guess a hidden name in the same batch as its load request.
        # Accept only schemas from the request that produced this batch, including after recovery.
        presented = execution.get("presented_tools", ())
        if ("discover_tools" in self.allowed_tools
                and execution.get("presented_catalog_hash") != self.ctx.state.get("tool_catalog_hash")):
            presented = [name for name in presented if name not in self.optional_tools]
        return [name for name in allowed if name in presented]

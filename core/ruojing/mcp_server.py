"""MCP stdio adapter; uses the official protocol SDK and our authenticated core API."""
from typing import Annotated, Literal

from pydantic import Field

from .always_on import ScheduleInput, SchedulePatch
from .client import CoreClient, segment
from .canvas_api import CanvasDoc
from .creation_requests import ProjectIn, RequestId
from .game_templates import TemplateRemix
from .verification_api import VerificationIn
from .playtesting import PlayScenario
from .web_rules import RuleSuite
from .iteration import CreationStage, ValidationBrief
from .quality import Quality
from .skill_parameters import SkillFormInput
from .runtime.adapters import RuntimeId
from .runtime.production_routes import ProductionRoute
from .runtime.creation_policy import GenerationOptions
from .submissions import AttachmentIn, CallResolution, PlanDecisionIn, ResumeIn, RunInput

Revision = Annotated[int, Field(ge=1)]


class WorkspaceCreate(ProjectIn):
    request_id: RequestId


def create_server(client=None):
    from mcp.server.fastmcp import FastMCP
    from mcp.types import ToolAnnotations

    core = client or CoreClient()
    server = FastMCP("RuoJing Workspaces")
    read = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
    write = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=False)
    execute = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=True)

    @server.resource("ruojing://workflow/game/start", mime_type="text/markdown")
    def game_workflow() -> str:
        """Create, build, play, and verify a RuoJing game."""
        return (
            "1. Resume a known project_id, or call create_workspace with a name, engine, dimension and request_id. "
            "Use the same request_id for identical retries. To start from a template, use list_game_templates "
            "and remix_game_template. Keep the returned project.id and editable prompt. Each remix creates a new copy.\n"
            "2. Submit the brief with submit_task and a separate request_id. Read get_run for progress, "
            "requested decisions, assigned skills and execution evidence. Use decide_plan for an approved plan.\n"
            "3. For a browser build, open the local URL from game_preview. Use game_use for real input and "
            "game_frame for its screenshots. For a rule-driven Web game, game_check_rules can replay fixed-seed "
            "actions against its gameplay rules.\n"
            "4. Read game_delivery for the current_revision, results and evidence. To verify a Web or DSL "
            "build, send that expected_revision, a request_id and a scoped acceptance contract with web_coverage "
            "to verify_game. Follow get_run and read game_delivery again for the current verdict."
        )

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False))
    def create_workspace(project: WorkspaceCreate) -> dict:
        """Create a game draft and return its project id. Read ruojing://workflow/game/start for next steps."""
        return core.request("POST", "/api/projects", project.model_dump())

    @server.tool(annotations=read)
    def list_game_templates() -> list[dict[str, object]]:
        """List built-in and saved game templates, controls, engine and customization options."""
        return core.request("GET", "/api/templates")

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False))
    def remix_game_template(template_id: str, remix: TemplateRemix) -> dict:
        """Create an independent project from a template. Returns the project and suggested creation prompt."""
        return core.request("POST", f"/api/templates/{segment(template_id)}/remix", remix.model_dump())

    @server.tool(annotations=read)
    def game_preview(project_id: str) -> dict:
        """Get the playable local preview URL for the current browser build."""
        return core.request("GET", f"/api/projects/{segment(project_id)}/preview")

    @server.tool(annotations=read)
    def game_check_rules(project_id: str, suite: RuleSuite) -> dict:
        """Replay fixed-seed routes in src/rules.js with QuickJS. Return trace hashes and final checks. Supports legacy browser hooks."""
        return core.request("POST", f"/api/projects/{segment(project_id)}/rule-checks", suite.model_dump(), timeout=90)

    @server.tool(annotations=read)
    def game_delivery(project_id: str) -> dict:
        """Read the current revision, scoped acceptance verdict, and evidence for this project."""
        return core.request("GET", f"/api/projects/{segment(project_id)}/delivery")

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=True))
    def verify_game(project_id: str, verification: VerificationIn) -> dict:
        """Start a version-frozen playtester and QA run. Use the revision from game_delivery and poll get_run."""
        return core.request("POST", f"/api/projects/{segment(project_id)}/verifications", verification.model_dump())

    @server.tool(annotations=read)
    def canvas_check(project_id: str) -> dict:
        """Read the saved canvas document and revision. A null revision means there is no saved canvas yet."""
        return core.request("GET", f"/api/projects/{segment(project_id)}/canvas")

    @server.tool(annotations=write)
    def canvas_save(project_id: str, doc: CanvasDoc, expected_revision: str | None) -> dict:
        """Create or edit the canvas. Preserve other nodes and edges. Pass the revision from canvas_check,
        or null for a new canvas. On conflict re-read and merge before retrying."""
        return core.request("PUT", f"/api/projects/{segment(project_id)}/canvas",
                            {"doc": doc.model_dump(by_alias=True), "expected_revision": expected_revision})

    @server.tool(annotations=execute)
    def generate_canvas_media(project_id: str, node_id: str, expected_revision: str, request_id: str) -> dict:
        """Start generation on a saved image, video, model3d or text node using the project's providers.
        Poll get_generation with the returned id. Reuse request_id on retry to avoid duplicate charges."""
        return core.request("POST", f"/api/projects/{segment(project_id)}/canvas/generations",
                            {"node_id": node_id, "expected_revision": expected_revision, "request_id": request_id})

    @server.tool(annotations=read)
    def get_generation(project_id: str, job_id: str) -> dict:
        """Read a generation job, including its status, output assets or text, and any provider error."""
        return core.request("GET", f"/api/projects/{segment(project_id)}/canvas/generations/{segment(job_id)}")

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False))
    def game_use(project_id: str, scenario: PlayScenario) -> dict:
        """Play a bounded sequence in a fresh isolated desktop or mobile browser for a Web/DSL project.
        Send inspect, click, key, touch or wait steps. Returns assertions, last observation and evidence
        paths. Use game_frame to see a recorded screenshot."""
        return core.request("POST", f"/api/projects/{segment(project_id)}/playtests",
                            scenario.model_dump(), timeout=180)

    @server.tool(annotations=read)
    def game_frame(project_id: str, evidence_id: str, frame: int):
        """View a recorded game_use screenshot by its zero-based index, in the same project."""
        import base64
        from mcp.server.fastmcp import Image
        result = core.request("GET", f"/api/projects/{segment(project_id)}/playtests/{segment(evidence_id)}/frames/{frame}")
        return Image(data=base64.b64decode(result["data"]), format="png")

    @server.tool(annotations=read)
    def list_workspaces() -> list:
        """List project workspaces, whose files, skills, memories and runs are scoped by project id."""
        return core.request("GET", "/api/projects")

    @server.tool(annotations=read)
    def get_workspace(project_id: str) -> dict:
        """Inspect workspace isolation policy, project skills and scheduler availability."""
        return core.request("GET", f"/api/projects/{segment(project_id)}/workspace")

    @server.tool(annotations=read)
    def get_run(run_id: str) -> dict:
        """Read actual execution state, routing decisions, usage, evidence and frozen references."""
        return core.request("GET", f"/api/runs/{segment(run_id)}")

    @server.tool(annotations=read)
    def list_runs(project_id: str) -> list:
        """List this project's runs to find pending plans, interrupted work and completed artifacts."""
        return core.request("GET", f"/api/projects/{segment(project_id)}/runs")

    @server.tool(annotations=read)
    def get_memories(project_id: str) -> dict:
        """Read attributed project memories, their revisions and lifecycle states."""
        return core.request("GET", f"/api/projects/{segment(project_id)}/memories")

    @server.tool(annotations=read)
    def get_usage(project_id: str) -> dict:
        """Model requests, tokens and call time per run, task session and model; prices are not stored."""
        return core.request("GET", f"/api/projects/{segment(project_id)}/usage")

    @server.tool(annotations=read)
    def list_reports(project_id: str) -> dict:
        """List Always-on result reports written to the workspace after scheduled runs finish or pause."""
        return core.request("GET", f"/api/projects/{segment(project_id)}/reports")

    @server.tool(annotations=read)
    def read_report(project_id: str, name: str) -> dict:
        """Read one Markdown report: outcome, acceptance, changed files and model usage of a scheduled run."""
        return core.request("GET", f"/api/projects/{segment(project_id)}/reports/{segment(name)}")

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=True))
    def submit_task(project_id: str, prompt: str, request_id: str, mode: Literal["agent", "auto", "team", "expert"] = "auto",
                    role: str | None = None, review_plan: bool = True, knowledge_enabled: bool = True,
                    team_id: str | None = None, skill_ids: list[str] | None = None,
                    quality: Quality | None = None, goal_mode: bool = False,
                    attachments: list[AttachmentIn] | None = None,
                    permission_mode: Literal["ask", "auto", "full"] = "auto",
                    full_access_confirmed: bool = False,
                    workflow: Literal["auto", "direct", "default", "custom"] = "auto",
                    workflow_steps: list[Literal["design", "model", "viewer", "audio"]] | None = None,
                    production_route: ProductionRoute | None = None,
                    harness_id: str = "default", creation_stage: CreationStage | None = None,
                    validation_brief: ValidationBrief | None = None, feedback_id: str | None = None,
                    conversation_id: str | None = None, expert_roles: list[str] | None = None,
                    generation_options: GenerationOptions | None = None,
                    max_run_tokens: Annotated[int, Field(strict=True, ge=1, le=100_000_000)] | None = None,
                    tool_profile: Literal["dsl_repair"] | None = None, queue_after_run_id: str | None = None,
                    game_wiki_enabled: bool | None = None, game_wiki_revision: str | None = None,
                    skill_inputs: list[SkillFormInput] | None = None,
                    runtime: RuntimeId = "native") -> dict:
        """Start work that may modify project files. Reuse request_id only to retry identical content.

        Read get_run, then decide_plan after the user approves. References are existing project files/assets.
        Uses the same workspace snapshots, task settings and QA gates as Web/CLI/IM.
        As in Web, expert mode executes directly; goal_mode explicitly skips plan review and allows more repair rounds.
        permission_mode="full" requires full_access_confirmed=true: the user must have explicitly approved
        host file writes and shell command execution for this task. Never set it from inferred intent.
        """
        task = RunInput(prompt=prompt, mode=mode, role=role, runtime=runtime, review_plan=review_plan,
                        expert_roles=expert_roles, generation_options=generation_options, tool_profile=tool_profile,
                        knowledge_enabled=knowledge_enabled, game_wiki_enabled=game_wiki_enabled,
                        game_wiki_revision=game_wiki_revision, team_id=team_id, skill_ids=skill_ids,
                        skill_inputs=skill_inputs or [],
                        quality=quality, max_run_tokens=max_run_tokens, goal_mode=goal_mode, attachments=attachments or [],
                        permission_mode=permission_mode, full_access_confirmed=full_access_confirmed,
                        workflow=workflow, workflow_steps=workflow_steps or [], production_route=production_route,
                        harness_id=harness_id, creation_stage=creation_stage,
                        validation_brief=validation_brief, feedback_id=feedback_id, conversation_id=conversation_id,
                        queue_after_run_id=queue_after_run_id)
        return core.submit(project_id, task.model_dump(), channel="mcp", request_id=request_id)

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False))
    def cancel_run(run_id: str) -> dict:
        """Cancel an authorized run; completed artifacts remain in its project."""
        return core.request("POST", f"/api/runs/{segment(run_id)}/cancel", {})

    @server.tool(annotations=execute)
    def decide_plan(run_id: str, decision: PlanDecisionIn) -> dict:
        """Apply the user's approval or revision of the current plan. Inspect get_run first.

        Answer indices start at zero. Feedback or a non-recommended choice triggers replanning,
        exactly as in Web; it does not silently approve a changed plan.
        """
        return core.request("POST", f"/api/runs/{segment(run_id)}/plan", decision.model_dump())

    @server.tool(annotations=execute)
    def resume_run(run_id: str, resolutions: list[CallResolution] | None = None,
                   max_run_tokens: Annotated[int, Field(strict=True, ge=1, le=100_000_000)] | None = None,
                   stage_tokens: dict[str, Annotated[int, Field(strict=True, ge=1, le=100_000_000)]] | None = None) -> dict:
        """Resume interrupted work after inspecting get_run. Unconfirmed writes require the user's
        explicit retry/skip decision for each session_id and key, except resumable remote
        generation calls: these default to reconnect (reuse accepted tasks and finish any
        never-submitted texture stage). An ask_user pause needs decision="answer" plus the
        user's value. Omitting decisions never approves a permission request.
        decision="allow_run" approves a pending call marked run_grantable and stops asking about
        the same tool for the rest of this run; use it only when the user asked for exactly that.
        A Token budget pause requires max_run_tokens: a new TOTAL allowance explicitly chosen
        by the user, greater than the current limit. Never infer permission to increase spending.
        For a stage pause, stage_tokens maps task IDs to the user's new TOTAL phase limits.
        """
        body = ResumeIn(resolutions=resolutions or [], max_run_tokens=max_run_tokens, stage_tokens=stage_tokens or {})
        return core.request("POST", f"/api/runs/{segment(run_id)}/resume", body.model_dump(exclude={"stage_tokens"} if not stage_tokens else set()))

    @server.tool(annotations=read)
    def list_schedules(project_id: str) -> list:
        """Read this project's schedules, current versions, active runs and result-report references."""
        return core.request("GET", f"/api/projects/{segment(project_id)}/schedules")

    @server.tool(annotations=execute)
    def create_schedule(project_id: str, schedule: ScheduleInput) -> dict:
        """Schedule authorized work while Core is running. start_at must include a timezone.

        A zero interval runs once; repeating work is bounded by max_runs. task accepts the full
        Web/CLI/IM task contract. Plan review applies to team/auto tasks unless goal_mode is explicitly enabled.
        """
        return core.request("POST", f"/api/projects/{segment(project_id)}/schedules", schedule.model_dump(mode="json"))

    @server.tool(annotations=execute)
    def set_schedule_enabled(project_id: str, schedule_id: str, enabled: bool, expected_version: Revision) -> dict:
        """Pause/resume future dispatches using the version from list_schedules. Does not cancel an active run."""
        body = SchedulePatch(enabled=enabled, expected_version=expected_version)
        return core.request("PATCH", f"/api/projects/{segment(project_id)}/schedules/{segment(schedule_id)}", body.model_dump())

    @server.tool(annotations=write)
    def delete_schedule(project_id: str, schedule_id: str, expected_version: Revision) -> dict:
        """Remove a schedule at its observed version. Core rejects removal while its associated run is active."""
        return core.request("DELETE", f"/api/projects/{segment(project_id)}/schedules/{segment(schedule_id)}?version={expected_version}")

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False))
    def add_memory(project_id: str, text: str,
                   kind: Literal["decision", "correction", "failure", "rejected"] = "decision") -> dict:
        """Record the user's project-specific knowledge with visible provenance. Does not update other projects."""
        return core.request("POST", f"/api/projects/{segment(project_id)}/memories", dict(text=text, kind=kind))

    @server.tool(annotations=write)
    def update_memory(project_id: str, memory_id: str, expected_revision: Revision, text: str | None = None,
                      enabled: bool | None = None, state: Literal["active", "resolved", "superseded"] | None = None,
                      restore_revision: Revision | None = None) -> dict:
        """Edit or restore a white-box memory at its observed revision. Restore cannot be combined with edits.
        Old revisions and frozen run references are preserved; stale writes are rejected by Core.
        """
        body = dict(expected_revision=expected_revision, text=text, enabled=enabled, state=state, restore_revision=restore_revision)
        return core.request("PATCH", f"/api/projects/{segment(project_id)}/memories/{segment(memory_id)}",
                            {key: value for key, value in body.items() if value is not None})

    @server.tool(annotations=read)
    def list_dreams(project_id: str) -> dict:
        """Inspect this project's Dream consolidation history and automatic consolidation setting."""
        return core.request("GET", f"/api/projects/{segment(project_id)}/memories/dreams")

    @server.tool(annotations=write)
    def dream_memories(project_id: str) -> dict:
        """Consolidate duplicate project memories into a reversible batch. Does not call a model."""
        return core.request("POST", f"/api/projects/{segment(project_id)}/memories/dream", {})

    @server.tool(annotations=write)
    def undo_dream(project_id: str, dream_id: str) -> dict:
        """Undo a Dream batch by appending revisions. Memories edited since consolidation are skipped."""
        return core.request("POST", f"/api/projects/{segment(project_id)}/memories/dreams/{segment(dream_id)}/undo", {})

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True))
    def distill_skill(project_id: str, run_id: str) -> dict:
        """Call the configured model once to propose a skill from a completed run of this project.
        Returns an unsaved draft for user review; records model usage and does not enable the skill.
        """
        return core.request("POST", f"/api/projects/{segment(project_id)}/workspace/skills/distill", dict(run_id=run_id))

    return server


def main():
    try:
        server = create_server()
    except ImportError as error:
        raise SystemExit('请先在 core 目录安装 MCP 可选依赖：python -m pip install ".[mcp]"') from error
    server.run(transport="stdio")


if __name__ == "__main__":
    main()

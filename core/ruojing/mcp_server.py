"""MCP stdio adapter; uses the official protocol SDK and our authenticated core API."""
from .client import CoreClient, segment


def create_server(client=None):
    from mcp.server.fastmcp import FastMCP
    from mcp.types import ToolAnnotations

    core = client or CoreClient()
    server = FastMCP("RuoJing Workspaces")
    read = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)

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

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=True))
    def submit_task(project_id: str, prompt: str, request_id: str, mode: str = "auto",
                    role: str | None = None, review_plan: bool = True, knowledge_enabled: bool = True) -> dict:
        """Start work that may modify project files. Reuse request_id only to retry identical content.

        A reviewed plan waits for explicit approval in the web frontend. Uses the same team and QA gates as Web/CLI.
        """
        return core.submit(project_id, dict(prompt=prompt, mode=mode, role=role, review_plan=review_plan,
                                            knowledge_enabled=knowledge_enabled), channel="mcp", request_id=request_id)

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=True))
    def cancel_run(run_id: str) -> dict:
        """Cancel an authorized run; completed artifacts remain in its project."""
        return core.request("POST", f"/api/runs/{segment(run_id)}/cancel", {})

    return server


def main():
    try:
        server = create_server()
    except ImportError as error:
        raise SystemExit('请先在 core 目录安装 MCP 可选依赖：python -m pip install ".[mcp]"') from error
    server.run(transport="stdio")


if __name__ == "__main__":
    main()

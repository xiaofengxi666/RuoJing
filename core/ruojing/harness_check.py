"""Offline harness checks and editable-bundle export: python -m ruojing.harness_check."""
import argparse
import json
import re
import sys
from pathlib import Path

from .runtime.context import estimate_text_tokens, estimate_tokens
from .runtime.harness import ENGINE_ROLES, export_default, load_harness, role_guide
from .runtime.production_routes import route_allows_tool

# These tools are added by Agent according to the run's frozen catalog and phase.
# A static prose mention is not evidence of an authorization error.
CONTEXT_TOOLS = frozenset({"ask_user", "view_image", "read_tool_output", "read_notes", "post_note", "use_skill",
                           "history_search", "history_read", "task_note", "inspect_run_status",
                           "search_knowledge", "read_knowledge", "read_canvas", "mcp_list_tools", "mcp_call_tool", "delegate_task"})
SCRIPT_REFERENCE = re.compile(r"\bpython(?:3)?\s+((?:\./)?scripts/[A-Za-z0-9_./-]+\.py)\b")


def validate(snapshot, *, directory=None, route="auto"):
    from .tools import builtin, canvas, knowledge, playtest  # noqa: F401 — register definitions, execute nothing
    from .runtime.tools import registry
    from .engines import ENGINE_TYPES

    issues, budgets = [], []
    content, roles = snapshot.content, snapshot.roles
    registered = set(registry.names())

    def issue(level, code, source, message):
        issues.append(dict(level=level, code=code, source=source, message=message))

    texts = {"roles/_shared.md": snapshot.shared_md}
    texts.update({f"roles/{key}.md": role.prompt for key, role in roles.items()})
    texts.update({f"guides/{key.replace('/', '-')}.md": text for key, text in content["guides"].items()})
    texts.update({f"tool-guides.json/{key}": value["instructions"] for key, value in snapshot.tool_guides.items()})
    for name in sorted(set(snapshot.tool_guides) - registered):
        issue("error", "unknown_tool_guide", "tool-guides.json", "未注册工具指南：" + name)
    for rule in content.get("hooks", []):
        if missing := set(rule["tools"]) - registered:
            issue("error", "unknown_hook_tool", "lifecycle.json", "Hook 筛选引用未注册工具：" + ", ".join(sorted(missing)))
    for identity, role in roles.items():
        source = f"roles/{identity}.md"
        if missing := set(role.tools) - registered:
            issue("error", "unknown_tool", source, "未注册的角色工具：" + ", ".join(sorted(missing)))
        if len(set(role.tools)) != len(role.tools):
            issue("warning", "duplicate_tool", source, "角色工具重复")
        # References to other experts and conditional instructions are intentionally warnings.
        mentions = set(re.findall(r"\b[a-z][a-z0-9_]+\b", role.prompt)) & registered
        unavailable = mentions - set(role.tools) - CONTEXT_TOOLS
        if unavailable:
            issue("warning", "tool_reference", source,
                  "正文提到本角色未声明的工具，请人工核对是否为跨角色说明：" + ", ".join(sorted(unavailable)))
        if route == "html" and identity == "modeler":
            continue
        for engine, engine_type in ENGINE_TYPES.items():
            if role.engines and engine not in role.engines:
                continue
            if route == "html" and engine != "web":
                continue
            for dimension in engine_type.dimensions:
                parts = [snapshot.shared_md, f"# 你的角色：{role.title}\n{role.prompt}"]
                if identity in ENGINE_ROLES:
                    parts.append(role_guide(snapshot.guide(engine, dimension), engine, dimension, identity))
                body = "\n\n".join(p for p in parts if p)
                names = sorted(n for n in (set(role.tools) | CONTEXT_TOOLS) & registered if route_allows_tool(route, n))
                if content.get("peer_review", {}).get("enabled") and any(
                        rule["reviewer_role"] == identity for rule in content["peer_review"]["policies"]):
                    names = sorted(set(names) | {"report_peer_review"})
                schema = registry.specs(names, guides=snapshot.tool_guides)
                tokens = estimate_tokens([{"role": "system", "content": body}], schema)
                row = dict(role=identity, engine=engine, dimension=dimension, route=route,
                           static_chars=len(body), static_text_tokens=estimate_text_tokens(body),
                           possible_tool_schema_tokens=estimate_tokens([], schema), static_and_tools_tokens=tokens,
                           possible_tools=names)
                budgets.append(row)
                label = f"{identity}/{engine}/{dimension}/{route}"
                if len(body) > content["caps"]["static_chars"]:
                    issue("error", "static_char_cap", label, f"常驻基础文本 {len(body)} 字符超过 {content['caps']['static_chars']}")
                if tokens > content["caps"]["static_tokens"]:
                    issue("error", "static_token_cap", label, f"基础文本与潜在工具 schema 估算 {tokens} tokens 超过 {content['caps']['static_tokens']}")

    # Only explicit bundled helper invocations are requirements. Output paths and
    # future game files mentioned in prose must not be mistaken for missing assets.
    root = Path(directory).resolve() if directory is not None else None
    for source, text in texts.items():
        for relative in sorted(set(SCRIPT_REFERENCE.findall(text))):
            path = (root / relative).resolve() if root else None
            if path is None or not path.is_relative_to(root) or not path.is_file():
                issue("error", "missing_script", source, f"显式引用的辅助脚本不存在：{relative}")
    if root and (root / "scripts").is_dir():
        for path in sorted((root / "scripts").rglob("*.py")):
            try:
                compile(path.read_bytes(), str(path), "exec")  # Parse/compile only; never execute helpers.
            except (SyntaxError, ValueError, OSError) as error:
                issue("error", "script_syntax", path.relative_to(root).as_posix(), str(error))
        issue("warning", "helpers_not_runtime", "scripts/", "本阶段仅检查脚本存在和语法；不会安装或执行这些辅助脚本")

    return dict(ok=not any(item["level"] == "error" for item in issues), harness_id=snapshot.id,
                harness_sha=snapshot.sha256, caps=content["caps"], issues=issues, budgets=budgets,
                scope="静态报告包含共享正文、角色正文、适用引擎指南与潜在动态工具 schema；"
                      "项目、团队、技能和知识等动态正文以任务 diagnostics.prompt_budget 为准。"
                      "不判断自然语言规则是否矛盾，不验证模型生成质量。")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("validate", help="离线检查默认配置或指定变体")
    check.add_argument("--directory", type=Path)
    check.add_argument("--route", choices=("auto", "engine", "html", "blender"))
    check.add_argument("--json", action="store_true", help="输出完整机器可读报告")
    export = commands.add_parser("init", help="将默认配置导出到一个新目录，便于编辑变体")
    export.add_argument("directory", type=Path)
    export.add_argument("--id", required=True)
    for name in ("tool-save", "tool-history", "tool-restore"):
        command = commands.add_parser(name, help="工具指南的保存、历史或恢复")
        command.add_argument("directory", type=Path)
        command.add_argument("tool")
        if name != "tool-history":
            command.add_argument("--expected-version", type=int, required=True)
        if name == "tool-save":
            command.add_argument("--file", type=Path, required=True, help="指南正文文件（UTF-8）")
            command.add_argument("--disabled", action="store_true")
        if name == "tool-restore":
            command.add_argument("--version", type=int, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command.startswith("tool-"):
            from .runtime.tool_guides import guide_history, save_guide
            if args.command == "tool-history":
                result = guide_history(args.directory, args.tool)
            else:
                result = save_guide(args.directory, args.tool, expected_version=args.expected_version,
                    instructions=args.file.read_text("utf-8-sig") if args.command == "tool-save" else None,
                    enabled=not getattr(args, "disabled", False), restore_version=getattr(args, "version", None))
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.command == "init":
            export_default(args.directory, args.id)
            print(f"已创建 harness：{args.directory.resolve()}")
            return 0
        snapshot = load_harness(directory=args.directory)
        report = validate(snapshot, directory=args.directory, route=args.route or snapshot.content.get("web_route") or "auto")
    except (ValueError, OSError) as error:
        report = dict(ok=False, issues=[dict(level="error", code="load_error", source=str(getattr(args, "directory", None)),
                                            message=str(error))], budgets=[])
    if getattr(args, "json", False):
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("校验通过" if report["ok"] else "校验失败")
        if report.get("harness_sha"):
            print(f"{report['harness_id']}  sha256={report['harness_sha']}")
            print(report["scope"])
        print("角色                     最大基础字符  最大基础+工具估算 tokens")
        for role in sorted({row["role"] for row in report["budgets"]}):
            rows = [row for row in report["budgets"] if row["role"] == role]
            print(f"{role:24} {max(row['static_chars'] for row in rows):>8}  {max(row['static_and_tools_tokens'] for row in rows):>10}")
        for item in report["issues"]:
            print(f"[{item['level']}] {item['source']}: {item['message']}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

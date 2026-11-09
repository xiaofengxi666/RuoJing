"""Host file and shell tools exposed only to runs with explicit full access."""
import asyncio
import os
import sys
from pathlib import Path

from pydantic import BaseModel, Field

from ..engines.base import run_process
from ..runtime.tools import ToolContext, ToolFailure, registry
from ..storage import TEXT_SUFFIXES, _atomic_write, content_revision


def _host_path(value: str) -> Path:
    if not value.strip() or "\x00" in value:
        raise ToolFailure("主机路径不能为空或包含 NUL 字符")
    path = Path(value.strip().strip('"')).expanduser()
    if not path.is_absolute():
        raise ToolFailure("主机工具要求绝对路径；工程内文件请使用普通文件工具")
    return path.resolve()


class HostReadArgs(BaseModel):
    path: str = Field(min_length=1, max_length=2000, description="本机文件绝对路径")
    offset: int = Field(0, ge=0, description="文本起始行，0 开始")
    limit: int = Field(800, ge=1, le=4000, description="最多读取行数")


@registry.register("host_read_file", "【完全访问】读取本机任意可读文件；返回文本行号与内容版本，二进制仅返回元数据。",
                   HostReadArgs, parallel_safe=True)
async def host_read_file(ctx: ToolContext, args: HostReadArgs):
    path = _host_path(args.path)
    data = await asyncio.to_thread(path.read_bytes)
    revision = content_revision(data)
    if path.suffix.lower() not in TEXT_SUFFIXES:
        return {"path": str(path), "binary": True, "size": len(data), "revision": revision}

    lines = data.decode("utf-8", errors="replace").splitlines()
    chunk = lines[args.offset:args.offset + args.limit]
    body = "\n".join(f"{index + args.offset + 1:>5}| {line}" for index, line in enumerate(chunk))
    more = len(lines) - args.offset - len(chunk)
    if more > 0:
        body += f"\n…（还有 {more} 行，用 offset 继续读取）"
    return {"path": str(path), "revision": revision, "content": body}


class HostWriteArgs(BaseModel):
    path: str = Field(min_length=1, max_length=2000, description="本机目标文件绝对路径")
    content: str = Field(description="完整 UTF-8 文本内容")
    expected_revision: str | None = Field(None, pattern=r"^[a-f0-9]{64}$",
        description="覆盖已有文件时必填，使用 host_read_file 返回的 revision")


@registry.register("host_write_file", "【完全访问】原子写入本机文本文件；覆盖前必须读取并传入当前版本。",
                   HostWriteArgs)
async def host_write_file(ctx: ToolContext, args: HostWriteArgs):
    path = _host_path(args.path)
    exists = await asyncio.to_thread(path.exists)
    if exists and not args.expected_revision:
        raise ToolFailure("覆盖本机已有文件前必须 host_read_file，并提供 expected_revision")
    if not exists and args.expected_revision:
        raise ToolFailure("目标文件不存在，不能提供 expected_revision；请核对路径")
    if exists:
        current = await asyncio.to_thread(path.read_bytes)
        if content_revision(current) != args.expected_revision:
            raise ToolFailure("文件在读取后已变化，请重新读取并合并", error_code="FILE_CONFLICT")
    data = args.content.encode("utf-8")
    await asyncio.to_thread(_atomic_write, path, data)
    return {"path": str(path), "size": len(data), "revision": content_revision(data)}


class HostCommandArgs(BaseModel):
    command: str = Field(min_length=1, max_length=10_000, description="在当前操作系统 Shell 中执行的完整命令")
    description: str = Field(min_length=1, max_length=500, description="执行目的与预期影响")
    cwd: str | None = Field(None, max_length=2000, description="可选的工作目录绝对路径，默认为当前工程")
    timeout: float = Field(60, gt=0, le=300, description="最长执行秒数，超时将终止进程树")


@registry.register("host_run_command", "【完全访问】执行本机 Shell 命令，可访问文件、进程与网络；超时或取消时结束进程树。",
                   HostCommandArgs, timeout=310)
async def host_run_command(ctx: ToolContext, args: HostCommandArgs):
    cwd = _host_path(args.cwd) if args.cwd else ctx.services.storage.game_dir(ctx.project_id).resolve()
    if not cwd.is_dir():
        raise ToolFailure("工作目录不存在或不是文件夹")
    if sys.platform == "win32":
        command = [os.environ.get("COMSPEC", "cmd.exe"), "/c", args.command]
    else:
        command = ["/bin/sh", "-c", args.command]
    returncode, output = await run_process(command, cwd=cwd, timeout=args.timeout)
    if returncode == -1 and output.startswith("进程超时"):
        raise ToolFailure(output, error_code="TOOL_TIMEOUT", uncertain=True)
    return {"returncode": returncode, "cwd": str(cwd), "output": output}

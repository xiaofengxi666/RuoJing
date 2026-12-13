import asyncio
import subprocess
import sys
from dataclasses import FrozenInstanceError

import pytest

from conftest import FakeModel, reply
from ruojing.library import LibraryConflict
from ruojing.runtime.rollout import RecoveryRequired
from ruojing.sdk import RuoJingClient


def test_embedded_sdk_does_not_load_app():
    subprocess.run([sys.executable, "-B", "-c", "import sys, ruojing.sdk; assert 'ruojing.app' not in sys.modules"],
                   check=True, timeout=45)


def test_sdk_uses_real_admission_and_returns_detached_status(tmp_path):
    model = FakeModel(lambda *_: reply("只给出规则说明。"))
    model.aclose = lambda: pytest.fail("外部模型应由调用方关闭")

    async def scenario():
        client = RuoJingClient(tmp_path, model=model)
        async with client:
            with pytest.raises(RecoveryRequired):
                async with RuoJingClient(tmp_path, model=model):
                    pytest.fail("不得复用活跃数据目录")
            pid = await client.create_project("示例", request_id="project.1")
            assert await client.create_project("示例", request_id="project.1") == pid
            options = dict(mode="expert", role="designer", request_id="run.1")
            rid = await client.submit(pid, "说明规则", **options)
            assert await client.submit(pid, "说明规则", **options) == rid
            with pytest.raises(LibraryConflict):
                await client.submit(pid, "不同的要求", **options)
            report = await client.wait(rid, timeout=20)
            assert report.status == "completed" and report.project_id == pid
            assert (report.prompt_tokens, report.completion_tokens, report.task_steps) == (10, 5, 1)
            assert "说明规则" not in repr(report) and len(model.requests) == 1
            with pytest.raises(FrozenInstanceError):
                report.status = "failed"
            assert client.status(rid) == report and not await client.cancel(rid)
        await client.aclose()
        with pytest.raises(RuntimeError):
            client.status(rid)
        async with RuoJingClient(tmp_path, model=model) as reopened:
            assert await reopened.wait(rid) == report
            assert await reopened.submit(pid, "说明规则", **options) == rid
            assert len(model.requests) == 1

    asyncio.run(scenario())


def test_sdk_timeout_does_not_cancel_and_explicit_cancel_stops_task(tmp_path):
    class WaitingModel:
        async def chat(self, *args, **kwargs):
            started.set()
            await asyncio.Event().wait()

    async def scenario():
        async with RuoJingClient(tmp_path, model=WaitingModel()) as client:
            pid = await client.create_project("等待")
            rid = await client.submit(pid, "分析关卡", mode="expert", role="designer")
            await asyncio.wait_for(started.wait(), 10)
            with pytest.raises(TimeoutError):
                await client.wait(rid, timeout=0.01)
            assert client.status(rid).status == "running"
            assert await client.cancel(rid)
            assert (await client.wait(rid)).status == "cancelled"

    started = asyncio.Event()
    asyncio.run(scenario())


def test_sdk_validates_before_admission_and_does_not_offer_full_access(tmp_path):
    model = FakeModel(lambda *_: pytest.fail("无效请求不能触发模型"))

    async def scenario():
        async with RuoJingClient(tmp_path, model=model) as client:
            with pytest.raises(ValueError):
                await client.create_project("   ")
            pid = await client.create_project("权限边界")
            with pytest.raises(ValueError, match="应用控制"):
                await client.submit(pid, "  @Computer use [示例] 查看界面")
            with pytest.raises(ValueError):
                await client.submit(pid, "测试预算", max_run_tokens=-1)
            with pytest.raises(ValueError):
                await client.submit(pid, "测试请求", request_id="非有效编号")
            with pytest.raises(TypeError):
                await client.submit(pid, "测试权限", permission_mode="full")
            assert not model.requests

    asyncio.run(scenario())

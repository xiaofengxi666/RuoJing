"""Public usage must include completed requests while their session is still running."""
import asyncio
from dataclasses import replace

import pytest

from conftest import call, reply, tool_results
from ruojing.runtime.team import Team
from ruojing.usage import UsageLedger


@pytest.mark.parametrize('budget', [0, 1000])
@pytest.mark.parametrize('vision', [False, True])
def test_usage_is_persisted_before_next_request_finishes_without_double_counting(services, monkeypatch, budget, vision):
    from test_view_image import PNG
    monkeypatch.setattr('ruojing.runtime.budget.estimate_tokens', lambda *a, **kw: 100)

    def script(messages, tools):
        if isinstance(messages[0]['content'], list):
            result = reply('a visible button')
        elif tool_results(messages):
            result = reply('检查完成')
        else:
            result = reply('', call('view_image', path='image.png') if vision
                           else call('read_file', path='palette.json'))
        result.usage['cached_tokens'] = 8
        return result

    svc = services(script)
    svc.settings.update({'agent': {'max_run_tokens': budget}})
    svc.roles['designer'] = replace(svc.roles['designer'], tools=['view_image' if vision else 'read_file'])
    pid = svc.storage.create_project('进行中的账本', 'web', '2d')['id']
    svc.storage.write_game_file(pid, 'palette.json', '{}')
    svc.storage.write_game_bytes(pid, 'image.png', PNG)
    original = svc.model.chat

    async def main():
        entered, release = asyncio.Event(), asyncio.Event()

        async def chat(messages, *args, **kwargs):
            if isinstance(messages[0]['content'], str) and tool_results(messages):
                entered.set()
                await release.wait()
            return await original(messages, *args, **kwargs)

        svc.model.chat = chat
        team = Team(svc)
        run = team.start(pid, '检查配色', 'expert', 'designer')
        task = team.active[run['id']]
        try:
            await asyncio.wait_for(entered.wait(), 5)
            assert not task.done() and run['status'] == 'running'
            completed = 2 if vision else 1
            ledger = UsageLedger(svc.storage).summary(pid)
            assert ledger['totals']['calls'] == completed
            assert ledger['totals']['prompt_tokens'] == completed * 10
            assert ledger['totals']['completion_tokens'] == completed * 5
            assert ledger['totals']['cached_tokens'] == completed * 8
            saved = svc.storage.find_run(run['id'])
            assert len(saved['session_model_calls']['task:task']) == completed
            assert saved['usage'] == run['usage'] == dict(prompt_tokens=completed * 10, completion_tokens=completed * 5)
        finally:
            release.set()
            await asyncio.wait_for(task, 5)
        assert run['status'] == 'completed', run.get('error')
        final = UsageLedger(svc.storage).summary(pid)
        assert final['totals']['calls'] == completed + 1
        assert final['totals']['prompt_tokens'] == (completed + 1) * 10
        assert final['totals']['completion_tokens'] == (completed + 1) * 5
        assert run['usage'] == dict(prompt_tokens=(completed + 1) * 10, completion_tokens=(completed + 1) * 5)

    asyncio.run(main())

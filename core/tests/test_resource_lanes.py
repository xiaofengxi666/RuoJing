"""Local concurrency contracts; no provider requests are dispatched."""
import asyncio

from conftest import reply
from ruojing.runtime.tools import Lanes


def test_settings_reload_preserves_unrelated_outstanding_permits(services):
    svc = services(lambda *_: reply("Synthetic quota fixture"))

    async def main():
        lanes = svc.lanes
        blender = lanes.use("blender")
        async with blender:
            svc.settings.update({"concurrency": {"image": 3}})
            svc.reload()
            waiting = asyncio.create_task(svc.lanes.use("blender").acquire())
            await asyncio.sleep(0)
            assert svc.lanes is lanes and svc.lanes.use("blender") is blender
            assert not waiting.done()
        await waiting
        blender.release()
        assert blender.in_use == 0

    asyncio.run(main())


def test_lower_capacity_drains_holders_before_admitting_waiters():
    async def main():
        lanes = Lanes({"image": 2})
        lane = lanes.use("image")
        await lane.acquire()
        await lane.acquire()
        first = asyncio.create_task(lane.acquire())
        second = asyncio.create_task(lane.acquire())
        await asyncio.sleep(0)
        lanes.configure({"image": 1})
        lane.release()
        await asyncio.sleep(0)
        assert not first.done() and not second.done()
        lane.release()
        await first
        assert not second.done() and lane.in_use == 1
        lane.release()
        await second
        lane.release()
        assert not lane.locked()

    asyncio.run(main())


def test_increase_wakes_waiters_and_cancelled_reserved_permit_is_returned():
    async def main():
        lanes = Lanes({"llm": 1})
        lane = lanes.use("llm")
        await lane.acquire()
        first = asyncio.create_task(lane.acquire())
        second = asyncio.create_task(lane.acquire())
        await asyncio.sleep(0)
        lanes.configure({"llm": 2})  # The first waiter owns a reserved permit now.
        first.cancel()
        await asyncio.gather(first, return_exceptions=True)
        await second
        assert lane.in_use == 2
        lane.release()
        lane.release()
        assert lane.in_use == 0

    asyncio.run(main())


def test_release_can_discard_cancelled_waiter_before_its_cleanup_runs():
    async def main():
        lane = Lanes({"engine": 1}).use("engine")
        await lane.acquire()
        waiter = asyncio.create_task(lane.acquire())
        await asyncio.sleep(0)
        waiter.cancel()
        lane.release()
        results = await asyncio.gather(waiter, return_exceptions=True)
        assert isinstance(results[0], asyncio.CancelledError)
        async with lane:
            assert lane.in_use == 1
        assert lane.in_use == 0

    asyncio.run(main())

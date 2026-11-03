"""Refresh live Blender dependencies at action boundaries and while the app runs."""
import asyncio

from .. import asset_lineage, creation_sources
from ..operations import OperationError
from .blender_rt import BlenderRT, BlenderRTError


class SceneObserver:
    interval = 2.0

    def __init__(self, services):
        self.services = services
        self.client_factory = BlenderRT
        self._lock = asyncio.Lock()
        self._task = None

    async def refresh(self, pid, *, client=None, required=True):
        client = client or self.client_factory()
        key = creation_sources.channel_id(client.base_url)
        storage = self.services.storage
        async with self._lock:
            owner = creation_sources.active(storage, key)
            if owner and owner[2] == "edit":
                return None
            try:
                if not self.services.library.blender_rt()["enabled"]:
                    raise BlenderRTError("Blender 实时通道未启用，当前场景版本无法确认。")
                observation = await client.scene_state()
                creation_sources.observe_scene(storage, pid, key, observation)
                return observation
            except asyncio.CancelledError:
                creation_sources.observation_unavailable(storage, key)
                raise
            except (BlenderRTError, OSError, ValueError, TypeError, KeyError) as error:
                creation_sources.observation_unavailable(storage, key)
                if required:
                    raise OperationError(f"场景版本无法确认：{error}", error_code="SCENE_STATE_UNKNOWN") from error
                return None

    async def refresh_project(self, pid, *, required=True):
        return await self.refresh_bindings(pid, creation_sources.snapshot(self.services.storage, pid), required=required)

    async def refresh_imports(self, pid, *, required=True):
        return await self.refresh_bindings(pid, asset_lineage.source_bindings(self.services.storage, pid), required=required)

    async def refresh_bindings(self, pid, bindings, *, required=True):
        client = self.client_factory()
        key = creation_sources.channel_id(client.base_url)
        for source in bindings:
            if source["channel"] != key:
                creation_sources.observation_unavailable(self.services.storage, source["channel"])
        if any(source["channel"] == key for source in bindings):
            return await self.refresh(pid, client=client, required=required)
        return None

    def start(self):
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._watch(), name="blender-scene-observer")

    async def _watch(self):
        while True:
            try:
                client = self.client_factory()
                key = creation_sources.channel_id(client.base_url)
                if not creation_sources.active(self.services.storage, key):
                    for project in self.services.storage.list_projects():
                        try:
                            if creation_sources.has_source(self.services.storage, project["id"], key):
                                await self.refresh(project["id"], client=client, required=False)
                                break  # All projects on the channel share this observation.
                        except (OperationError, OSError, ValueError, KeyError):
                            continue
            except (OperationError, OSError, ValueError, KeyError):
                # Damaged/unavailable project storage must not kill observation
                # for the entire service; action-boundary checks still surface it.
                pass
            await asyncio.sleep(self.interval)

    async def close(self):
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

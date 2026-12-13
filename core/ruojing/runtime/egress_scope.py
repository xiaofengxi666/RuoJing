"""Per-call egress credentials and live, call-scoped domain approvals."""
import asyncio
import uuid
from contextlib import asynccontextmanager
from contextvars import ContextVar

from ..egress_proxy import proxy_environment
from ..process_env import managed_proxy_env

_current_call = ContextVar("ruojing_egress_call", default=None)


class LivePermissions:
    def __init__(self):
        self._pending = {}

    def cards(self, run_id):
        return [card for card, _, _ in self._pending.values() if card["run_id"] == run_id]

    async def request(self, ctx, tool, detail, *, target, scope, timeout=600):
        if not ctx.run_id:
            return None
        if len(self._pending) >= 64:
            return None
        identity = uuid.uuid4().hex
        options = [{"id": "allow", "label": "允许此次连接", "allow": True},
                   {"id": "deny", "label": "拒绝此次连接", "allow": False}]
        card = dict(id=identity, run_id=ctx.run_id, task_id=ctx.task_id,
                    call_id=ctx.active_call_id or ctx.active_call_key, tool=tool,
                    detail=detail, options=options)
        answer = asyncio.get_running_loop().create_future()

        def record(choice, actor):
            if ctx.record_permission:
                decision = "ask" if actor == "policy" else "allow" if choice else "deny"
                ctx.record_permission(dict(tool=tool, actor=actor, rule="egress_domain",
                    decision=decision, task_id=ctx.task_id, target=target, scope="call",
                    call_key=ctx.active_call_key, reason=f"{detail} {scope}"))

        record(None, "policy")
        self._pending[identity] = card, answer, record
        ctx.emit("permission.live", {"cards": self.cards(ctx.run_id)})
        try:
            async with asyncio.timeout(timeout):
                return await answer
        except TimeoutError:
            return None
        finally:
            self._pending.pop(identity, None)
            ctx.emit("permission.live", {"cards": self.cards(ctx.run_id)})

    def resolve(self, run_id, identity, option):
        entry = self._pending.get(identity)
        if entry is None:
            return False
        card, answer, record = entry
        if card["run_id"] != run_id or answer.done():
            return False
        selected = next((item for item in card["options"] if item["id"] == option), None)
        if selected is None:
            return False
        record(selected["allow"], "user")
        answer.set_result(option)
        return True


class EgressCall:
    def __init__(self, services, tool, ctx, arguments, decision):
        self.services = services
        self.tool = tool
        self.ctx = ctx
        self.arguments = arguments or {}
        self.decision = decision
        self.proxy = services.egress_proxy
        self.credential = None

    async def start(self):
        if self.proxy is None:
            return
        address = await self.proxy.start()
        tag = f"{self.ctx.run_id if self.ctx else 'direct'}/{self.ctx.active_call_key if self.ctx else self.tool}/{uuid.uuid4().hex}"
        self.credential = self.proxy.mint_call_credential(tag)
        env = proxy_environment(self.credential, address)
        self._env_token = managed_proxy_env.set(env)
        if self.ctx is not None and self.ctx.run_id:
            self.proxy.register_call_decider(tag, self.approve, call_key=tag)

    async def approve(self, origin):
        if self.ctx is None or not self.ctx.run_id:
            return False
        from .permissions import POLICY_VERSION, call_decision, fingerprint

        if origin.startswith("["):
            host = origin[1:origin.index("]")].lower()
        else:
            host = origin.rsplit(":", 1)[0].lower().rstrip(".")
        root = str(self.services.storage.game_dir(self.ctx.project_id).resolve())
        target = fingerprint([
            POLICY_VERSION, self.ctx.project_id, root, self.ctx.run_id, self.ctx.session_id,
            self.ctx.task_id, self.ctx.active_call_key, self.tool, self.arguments,
            {"egress_authority": origin},
        ])
        if self.ctx.approval_target == target:
            return True
        if self.ctx.review_permission_grants:
            for record in self.ctx.review_permission_grants():
                if (isinstance(record, dict) and record.get("actor") == "user"
                        and record.get("decision") == "allow" and record.get("scope") == "call"
                        and record.get("tool") == self.tool and record.get("target") == target):
                    return True
        decision = call_decision(
            self.ctx, self.tool, self.arguments, root, {"egress_authority": origin},
            "egress_domain", f"受管进程请求访问 {host}，且该域名未在白名单中。",
        )
        choice = await self.services.live_permissions.request(
            self.ctx, self.tool, f"未放行域名 {origin}",
            target=decision.target, scope="当前运行、工具调用、参数和目标域名、端口均完全匹配",
            timeout=self.proxy.hold_timeout,
        )
        return choice == "allow"

    async def close(self):
        if self.credential is None:
            return
        self.proxy.unregister_call_decider(self.credential.tag)
        self.proxy.revoke_credential(self.credential)
        managed_proxy_env.reset(self._env_token)
        self.credential = None


@asynccontextmanager
async def managed_egress(services, tool, ctx=None, arguments=None, decision=None):
    proxy = getattr(services, "egress_proxy", None)
    if proxy is None or _current_call.get() is not None:
        yield
        return
    call = EgressCall(services, tool, ctx, arguments, decision)
    await call.start()
    token = _current_call.set(call)
    try:
        yield
    finally:
        _current_call.reset(token)
        await call.close()

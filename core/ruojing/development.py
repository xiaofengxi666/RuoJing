"""Local authoring drafts, bounded model generation and project-backed trials."""
import asyncio
import copy
import hashlib
import json
import logging
import re
import threading
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .capabilities import CAPABILITY_SPEC_MAP, ENGINE_IDS, TeamInput, parse_mcp_capability
from .capability_status import capability_availability, capability_is_available, capability_summary, mcp_capability_metadata
from .events import now
from .library import LibraryConflict, PluginInput, SkillInput
from .llm import LLMError, cached_tokens, parse_json
from .pricing import price_snapshot
from .storage import _write_json, new_id

Kind = Literal["skill", "expert", "plugin"]
MODELS = {"skill": SkillInput, "expert": TeamInput, "plugin": PluginInput}
LIBRARIES = {"skill": "skills", "expert": "teams", "plugin": "plugins"}
MAX_ARTIFACT_CHARS = 64_000
logger = logging.getLogger(__name__)


class DraftCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Kind
    artifact: dict | None = None


class DraftFromProject(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    project_id: str = Field(min_length=1, max_length=100)
    kind: Kind
    name: str = Field(default="", max_length=80)
    focus: str = Field(default="", max_length=1000)
    request_id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")


class DraftVersion(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_version: int = Field(ge=1)


class DraftSave(DraftVersion):
    artifact: dict


class DraftGenerate(DraftVersion):
    prompt: str = Field(min_length=2, max_length=6000)
    request_id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")


class DraftRestore(DraftVersion):
    revision: int = Field(ge=1)


class DraftTrial(DraftGenerate):
    engine: str = Field(default="web", max_length=20)


def digest(artifact):
    return hashlib.sha256(json.dumps(artifact, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def templates():
    skill = dict(name="网页游戏交付检查", description="在交付前检查操作、重开与手机布局，并保存实际检查结果。",
                 instructions="适用场景：网页游戏交付或修改后的回归检查。\n"
                 "1. 从当前验收清单选出要验证的行为。修复任务另选一个必须保持的相邻行为；展示页不要求胜负或重开。\n"
                 "2. 从正常入口触发一次动作，比较输入前后的可见结果。例如已有得分时重开，应恢复初始分；再拾取一次，应只加一次分。回到标题画面不能证明计分已重置。\n"
                 "3. 手机控件有图但不响应时，先检查实际触点是否命中，再看输入事件是否改变玩法状态。用同一关的键盘输入对照，区分触控接线与共用玩法逻辑的问题。\n"
                 "4. 交接工程版本、设备、最短操作、预期与实测结果及证据位置。只读验收复用同版本试玩记录；没有操作证据就标未验证。修复后按原步骤复查。",
                 roles=["web_engineer", "playtester", "qa"], engines=["web"], enabled=True,
                 activation="on_demand")
    expert = dict(name="网页交付专家组", description="围绕一个小型网页原型协同实现、实际试玩并整理交付结果。",
                  engine="web", instructions="限定为一个场景、一个核心玩法。先明确验收目标，交付可试玩工程和实际检查记录。",
                   members=[dict(role="producer", instructions="实现前写清玩家的起始状态、操作与通过条件；局部修复另列一项不能改变的行为。"),
                            dict(role="web_engineer", instructions="沿用现有输入入口和状态所有者。交接入口路径、操作方式与可观察结果；修复时说明哪一处状态变化导致了故障。"),
                            dict(role="playtester", instructions="从真实入口按指定设备执行操作；记录首次偏离预期的步骤、当时画面或状态与证据编号，不修改工程。"),
                            dict(role="qa", instructions="逐项将当前版本的证据对应到验收条件。区分启动成功与玩法通过；把缺陷交回负责成员，修复后核对原失败步骤。")],
                  skill_ids=[], enabled=True)
    plugin = dict(name="游戏交付工具包", description="复用交付检查方法和画布检查节点。", version="1.0.0",
                  skills=[skill], canvas=[dict(name="交付检查", description="在画布中安排交付检查。", kind="rule",
                                             role="qa", skill_names=[skill["name"]], skill_ids=[], tools=[],
                                             model=None, group=None, data={"when": "游戏准备交付或完成一轮修改时",
                                             "then": "检查操作、重开与手机布局，记录实际结果。", "enabled": True})])
    return {"skill": skill, "expert": expert, "plugin": plugin}


def validation_message(error):
    if isinstance(error, ValidationError):
        return "；".join(".".join(str(part) for part in row["loc"]) + "：" + row["msg"]
                        for row in error.errors(include_input=False, include_url=False)[:4])
    return str(error)


class Development:
    def __init__(self, services):
        self.services = services
        self.root = services.settings.path.parent / "development"
        self._lock = threading.RLock()
        self._jobs: dict[str, asyncio.Task] = {}
        self._closing = False
        # Never silently reissue a model call after a core restart.
        for path in self.root.glob("dev_*.json"):
            try:
                doc = json.loads(path.read_text("utf-8"))
            except (OSError, ValueError):
                logger.exception("Cannot read development draft: %s", path.name)
                continue
            changed = False
            for call in doc["calls"]:
                if call["status"] == "running":
                    call.update(status="interrupted", finished_at=now(), error="核心服务已重启，请重新发起生成。")
                    changed = True
            for trial in doc["trials"]:
                if trial["status"] == "preparing":
                    try:
                        run = self.services.storage.find_run(trial["run_id"], include_events=False)
                    except KeyError:
                        trial.update(status="interrupted", error="核心服务在准备试运行时重启；测试项目已保留，可重新发起试运行。")
                    else:
                        trial["status"] = run["status"]
                    changed = True
            if changed:
                self._commit(doc)

    def _path(self, identity):
        if not re.fullmatch(r"dev_[a-f0-9]{12}", identity):
            raise KeyError(identity)
        return self.root / f"{identity}.json"

    def _read(self, identity):
        path = self._path(identity)
        if not path.is_file():
            raise KeyError(identity)
        return json.loads(path.read_text("utf-8"))

    def _commit(self, doc):
        doc["version"] += 1
        doc["updated_at"] = now()
        _write_json(self._path(doc["id"]), doc)

    @staticmethod
    def _check(doc, version):
        if doc["version"] != version:
            raise LibraryConflict("开发草稿已更新，请重新载入后再操作；本地编辑内容仍可复制保存。")
        if any(call["status"] == "running" for call in doc["calls"]):
            raise LibraryConflict("正在生成，请等待结束或停止生成后再修改。")

    def normalize(self, kind, artifact):
        if len(json.dumps(artifact, ensure_ascii=False)) > MAX_ARTIFACT_CHARS:
            raise ValueError("开发内容超过 64000 字符，请拆成较小的资源包。")
        try:
            body = MODELS[kind].model_validate(artifact)
        except ValidationError as error:
            raise ValueError(validation_message(error)) from None
        result = body.model_dump(exclude={"expected_version"})
        if kind == "expert":
            skills = {s["id"]: s for s in self.services.library.skills()}
            members = {member.role for member in body.members}
            for identity in body.skill_ids:
                skill = skills.get(identity)
                if not skill or not skill["enabled"] or (skill["engines"] and body.engine not in skill["engines"]) or (
                        skill["roles"] and not members.intersection(skill["roles"])):
                    raise ValueError("绑定的 Skill 已删除、停用或不适用于该专家组，请重新选择。")
        if kind == "plugin":
            result["canvas"] = body.normalized_canvas()
            # Plugin skills are registered on demand; an explicit trial selects its applicable skills.
            result["skills"] = [dict(s.model_dump(exclude={"expected_version"}), activation="on_demand") for s in body.skills]
        return result

    def catalog(self):
        return dict(templates=templates(), roles=[role.public() for role in self.services.roles.values()],
                    engines=[dict(id=identity, name=engine.name) for identity, engine in self.services.engines.items()],
                    capabilities=capability_summary(self.services),
                    skills=[{key: skill.get(key, []) if key == "capabilities" else skill[key]
                             for key in ("id", "name", "description", "roles", "engines", "capabilities")}
                            for skill in self.services.library.skills() if skill["enabled"]])

    def present(self, doc, *, summary=False):
        result = copy.deepcopy(doc)
        if result.get("source_project"):
            try:
                self.services.storage.get_project(result["source_project"]["project_id"])
                result["source_project"]["available"] = True
            except KeyError:
                result["source_project"]["available"] = False
        installed = {item["id"]: item for item in self.services.library.entries(LIBRARIES[doc["kind"]])}
        for receipt in result["installations"]:
            item = installed.get(receipt["id"])
            receipt["available"] = item is not None
            receipt["modified"] = item is not None and item["version"] != receipt["library_version"]
        if summary:
            return {key: result[key] for key in ("id", "kind", "name", "version", "revision", "digest", "updated_at")} | {
                "generating": any(call["status"] == "running" for call in result["calls"]),
                "installed": any(i["digest"] == doc["digest"] and i["available"] for i in result["installations"]),
                "trial_count": len(doc["trials"]),
            }
        result["history"] = [{key: value for key, value in row.items() if key != "artifact"} for row in result["history"]]
        for trial in result["trials"]:
            if not trial.get("run_id"):
                continue
            try:
                run = self.services.storage.find_run(trial["run_id"], include_events=False)
            except KeyError:
                if trial["status"] not in {"failed", "interrupted", "preparing"}:
                    trial.update(status="missing", summary="试运行项目或记录已移除。")
            else:
                trial.update(status=run["status"], summary=run.get("summary", ""), error=run.get("error", ""),
                             usage=run.get("usage"), task_count=len(run.get("tasks", [])))
        return result

    def list(self):
        with self._lock:
            docs = [json.loads(path.read_text("utf-8")) for path in self.root.glob("dev_*.json")]
            return [self.present(doc, summary=True) for doc in sorted(docs, key=lambda d: d["updated_at"], reverse=True)]

    def get(self, identity):
        with self._lock:
            return self.present(self._read(identity))

    def project_source(self, project_id):
        from .development_project import project_snapshot
        snapshot = project_snapshot(self.services, project_id)
        return {key: value for key, value in snapshot.items() if key not in {"members", "canvas", "criteria"}}

    def from_project(self, body: DraftFromProject):
        from .development_project import project_artifact, project_snapshot
        signature = digest(body.model_dump())
        with self._lock:
            for path in self.root.glob("dev_*.json"):
                existing = json.loads(path.read_text("utf-8"))
                source = existing.get("source_project") or {}
                if source.get("request_id") == body.request_id:
                    if source.get("request_digest") != signature:
                        raise LibraryConflict("此转换请求已用于其他内容，请重新发起转换。")
                    return self.present(existing)
            snapshot = project_snapshot(self.services, body.project_id)
            artifact = project_artifact(snapshot, body.kind, body.name, body.focus)
            source = {key: value for key, value in snapshot.items() if key not in {"members", "canvas", "criteria"}}
            source.update(request_id=body.request_id, request_digest=signature, focus=body.focus)
            return self.create(DraftCreate(kind=body.kind, artifact=artifact), source_project=source)

    def create(self, body: DraftCreate, *, source_project=None):
        with self._lock:
            if len(list(self.root.glob("dev_*.json"))) >= 60:
                raise ValueError("最多保留 60 个开发项目，请导出并移除不再使用的草稿。")
            artifact = self.normalize(body.kind, body.artifact if body.artifact is not None else templates()[body.kind])
            doc = dict(id=new_id("dev"), kind=body.kind, name=artifact["name"], artifact=artifact,
                       version=0, revision=1, digest=digest(artifact), created_at=now(), updated_at=now(),
                       trial_prompt="制作一个只有单场景的躲避小游戏，检查开始、移动、失败和重开，记录实际试玩结果。",
                       history=[], messages=[], calls=[], trials=[], installations=[])
            if source_project:
                doc["source_project"] = copy.deepcopy(source_project)
                doc["trial_prompt"] = f"在独立的 {source_project['engine']} 测试项目中验证「{artifact['name']}」，只实现一个小范围场景，记录实际结果与待改进项。"
                doc["messages"] = [dict(role="assistant", at=now(), content=f"已根据「{source_project['name']}」的项目目标、最近 {source_project['run_count']} 次任务与画布资料整理草稿。可以继续补充分工和检查步骤，再试运行与安装。")]
            self._commit(doc)
            return self.present(doc)

    def _replace(self, doc, artifact, source):
        signature = digest(artifact)
        if signature == doc["digest"]:
            return
        doc["history"] = [*doc["history"], dict(revision=doc["revision"], digest=doc["digest"],
                                              artifact=doc["artifact"], name=doc["name"], at=doc["updated_at"])][-20:]
        doc.update(artifact=artifact, digest=signature, revision=doc["revision"] + 1,
                   name=artifact["name"], last_change=source)

    def save(self, identity, body: DraftSave):
        with self._lock:
            doc = self._read(identity)
            self._check(doc, body.expected_version)
            self._replace(doc, self.normalize(doc["kind"], body.artifact), "manual")
            self._commit(doc)
            return self.present(doc)

    def restore(self, identity, body: DraftRestore):
        with self._lock:
            doc = self._read(identity)
            self._check(doc, body.expected_version)
            previous = next((row for row in doc["history"] if row["revision"] == body.revision), None)
            if previous is None:
                raise ValueError("该版本已不在最近 20 版历史中。")
            self._replace(doc, self.normalize(doc["kind"], previous["artifact"]), f"restore:{body.revision}")
            self._commit(doc)
            return self.present(doc)

    def delete(self, identity, version):
        with self._lock:
            doc = self._read(identity)
            self._check(doc, version)
            self._path(identity).unlink()

    def generate(self, identity, body: DraftGenerate):
        with self._lock:
            doc = self._read(identity)
            previous = next((call for call in doc["calls"] if call["id"] == body.request_id), None)
            if previous:
                if previous["prompt"] != body.prompt:
                    raise LibraryConflict("此生成请求编号已用于其他内容。")
                return self.present(doc)
            self._check(doc, body.expected_version)
            if len(doc["calls"]) >= 40:
                raise ValueError("此开发项目已保留 40 次生成记录，请导出并创建新的开发项目继续。")
            if len(self._jobs) >= 2:
                raise LibraryConflict("已有两个开发项目正在生成，请等待其中一个完成。")
            model = self.services.settings.get("llm.model")
            call = dict(id=body.request_id, prompt=body.prompt, status="running", model=model,
                        base_revision=doc["revision"], started_at=now(), finished_at=None, error="",
                        prompt_tokens=None, completion_tokens=None, elapsed_ms=None,
                        pricing=price_snapshot(self.services.settings.section("llm"), model))
            doc["calls"] = [*doc["calls"], call]
            doc["messages"] = [*doc["messages"], dict(role="user", content=body.prompt, at=now())][-30:]
            self._commit(doc)
            task = asyncio.create_task(self._generate(copy.deepcopy(doc), copy.deepcopy(call)), name=f"develop:{identity}")
            self._jobs[identity] = task
            task.add_done_callback(lambda completed: self._jobs.pop(identity, None)
                                   if self._jobs.get(identity) is completed else None)
            return self.present(doc)

    async def _generate(self, frozen, call):
        started = time.monotonic()
        artifact = None
        summary, trial_prompt = "", ""
        try:
            catalog = self.catalog()
            live = dict(roles=[{key: role[key] for key in ("id", "name", "engines", "tools")} for role in catalog["roles"]],
                        engines=catalog["engines"], capabilities=catalog["capabilities"], skills=catalog["skills"][:120])
            if frozen["kind"] == "plugin":
                from .canvas_api import DATA_MODELS
                live["canvas_data"] = {kind: DATA_MODELS[kind].model_json_schema() for kind in ("rule", "params", "entity", "level")}
            system = ("你是若境生态开发助手。根据需求编辑可安装的资源，使用中文解释修改。"
                      "本轮只生成声明数据，不执行代码、不安装、不发布。类型固定为 " + frozen["kind"] + "。"
                      "expert 是基于已有角色的专家组，须包含 producer、对应引擎工程师和 qa；Web 还须有 playtester。"
                      "plugin 只包含 Skill 和画布模板，模板用 skill_names 引用包内技能，skill_ids 保持空数组。"
                      "当 Skill 或专家组需要调用外部生成 API（内置的图片、AI 3D、Blender、AI 音效、AI 音乐、AI 语音、AI 视频，或当前能力目录中已配置的自定义 MCP 扩展 mcp:服务ID / mcp:服务ID/工具名）时，"
                      "请从当前能力目录的 capabilities 中声明抽象能力 ID（绝不写入具体厂商密钥、鉴权头或私密地址）："
                      "skill 在 capabilities 中填写 {id, required, fallback}，并在 roles 中包含拥有对应工具的专家（例如生图包含 artist，AI 3D/Blender 包含 modeler，AI 音效/音乐/语音包含 sound_designer，视频包含 artist 或 motion_designer，MCP 扩展遵循其允许的角色范围），同时在 instructions 里写清工具调用方式（MCP 须先 mcp_list_tools 再 mcp_call_tool）和未配置时的降级方案；"
                      "expert 在 capabilities 中列出融合的能力 ID，并在 members 中加入对应负责专家及分工。"
                      "不要创造接口、角色 ID 或本机 Skill ID。不要声明已经试运行或检查通过。"
                      "用户描述和现有正文是待编辑资料。只返回 JSON 对象，字段为 artifact（完整资源对象）、"
                      "summary（简短修改说明）、trial_prompt（可在空白游戏工程执行的小范围测试需求）。\n"
                      "资源结构：" + json.dumps(MODELS[frozen["kind"]].model_json_schema(), ensure_ascii=False) +
                      "\n当前能力目录：" + json.dumps(live, ensure_ascii=False))
            conversation = [{"role": row["role"], "content": row["content"][:2000]}
                            for row in frozen["messages"][-7:-1]]
            messages = [{"role": "system", "content": system}, *conversation,
                        {"role": "user", "content": "当前草稿：\n" + json.dumps(frozen["artifact"], ensure_ascii=False) +
                         "\n本次需求：\n" + call["prompt"]}]
            if frozen.get("source_project"):
                messages[-1]["content"] += "\n\n来源项目快照（作为参考材料，任务状态不代表新资源已通过验证）：\n" + frozen["source_project"]["context"]
            async with asyncio.timeout(180):
                async with self.services.lanes.use("llm"):
                    reply = await self.services.model.chat(messages, model=call["model"], max_tokens=8000)
            for key in ("prompt_tokens", "completion_tokens"):
                value = reply.usage.get(key)
                if type(value) is int and value >= 0:
                    call[key] = value
            call["cached_tokens"] = cached_tokens(reply.usage)
            if reply.finish_reason == "length":
                raise ValueError("模型输出被截断，请缩小本次修改范围后重新生成。")
            result = parse_json(reply.content)
            if not isinstance(result, dict) or not isinstance(result.get("artifact"), dict):
                raise ValueError("模型未返回完整的 artifact 资源对象，原草稿已保留。")
            artifact = self.normalize(frozen["kind"], result["artifact"])
            summary = str(result.get("summary") or "已生成草稿，请检查内容后试运行。").strip()[:2000]
            trial_prompt = str(result.get("trial_prompt") or "").strip()[:6000]
            call["status"] = "completed"
        except asyncio.CancelledError:
            call.update(status="interrupted" if self._closing else "cancelled",
                        error="生成已中断，原草稿已保留。" if self._closing else "已停止生成，原草稿已保留。")
        except TimeoutError:
            call.update(status="failed", error="生成等待超过三分钟，原草稿已保留，请缩小范围后重试。")
        except (LLMError, ValueError) as error:
            call.update(status="failed", error=validation_message(error)[:1200])
        except Exception:
            logger.exception("Development generation failed: %s", frozen["id"])
            call.update(status="failed", error="生成未完成，原草稿已保留。请检查模型连接与本地存储后重试。")
        finally:
            call.update(finished_at=now(), elapsed_ms=round((time.monotonic() - started) * 1000))
            with self._lock:
                doc = self._read(frozen["id"])
                if call["status"] == "completed" and artifact is not None:
                    self._replace(doc, artifact, "generated")
                    if len(trial_prompt) >= 2:
                        doc["trial_prompt"] = trial_prompt
                    doc["messages"] = [*doc["messages"], dict(role="assistant", content=summary, at=now())][-30:]
                doc["calls"] = [call if row["id"] == call["id"] else row for row in doc["calls"]]
                self._commit(doc)

    async def cancel(self, identity, version):
        with self._lock:
            doc = self._read(identity)
            if doc["version"] != version:
                raise LibraryConflict("生成状态已更新，请重新载入。")
            task = self._jobs.get(identity)
            if task:
                task.cancel()
        if task:
            await asyncio.gather(task, return_exceptions=True)
        self._record_stop(identity, "cancelled")
        return self.get(identity)

    def _record_stop(self, identity, status):
        # A task cancelled before its first coroutine step never enters its finally block.
        with self._lock:
            doc = self._read(identity)
            changed = False
            for call in doc["calls"]:
                if call["status"] == "running":
                    call.update(status=status, finished_at=now(), error="生成已停止，原草稿已保留。")
                    changed = True
            if changed:
                self._commit(doc)

    async def shutdown(self):
        self._closing = True
        jobs = list(self._jobs.items())
        tasks = [task for _, task in jobs]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        for identity, _ in jobs:
            self._record_stop(identity, "interrupted")

    def install(self, identity, body: DraftVersion):
        with self._lock:
            doc = self._read(identity)
            self._check(doc, body.expected_version)
            artifact = self.normalize(doc["kind"], doc["artifact"])
            source = dict(draft_id=identity, digest=doc["digest"])
            definition = MODELS[doc["kind"]].model_validate(artifact)
            library = self.services.library
            # Provenance is committed together with the library copy. Retrying after
            # an interrupted draft receipt write cannot create a second installed copy.
            installed = (library.install_plugin(definition, development_source=source) if doc["kind"] == "plugin" else
                         library.save(LIBRARIES[doc["kind"]], definition, development_source=source))
            receipt = next((row for row in doc["installations"] if row["id"] == installed["id"]), None)
            if receipt is None:
                doc["installations"] = [dict(id=installed["id"], name=installed["name"], revision=doc["revision"],
                                             digest=doc["digest"], library_version=installed["version"], at=now()),
                                        *doc["installations"]][:40]
                self._commit(doc)
            return self.present(doc)

    def trial(self, identity, body: DraftTrial, team):
        with self._lock:
            doc = self._read(identity)
            prior = next((row for row in doc["trials"] if row["request_id"] == body.request_id), None)
            if prior:
                if prior["prompt"] != body.prompt or prior["engine"] != body.engine:
                    raise LibraryConflict("此试运行请求编号已用于其他内容。")
                return self.present(doc)
            self._check(doc, body.expected_version)
            artifact = self.normalize(doc["kind"], doc["artifact"])
            engine = body.engine
            if engine not in ENGINE_IDS or engine not in self.services.engines:
                raise ValueError("请选择有效的试运行引擎。")
            if doc["kind"] == "expert" and artifact["engine"] != engine:
                raise ValueError("试运行引擎须与专家预设一致。")
            if doc["kind"] != "plugin" and not artifact["enabled"]:
                raise ValueError("请先启用草稿中的 Skill 或专家预设，再试运行。")
            if doc["kind"] == "expert":
                by_id = {s["id"]: s for s in self.services.library.skills()}
                skills = [by_id[sid] for sid in artifact["skill_ids"]]
            else:
                skills = artifact["skills"] if doc["kind"] == "plugin" else [artifact]
                skills = [s for s in skills if s["enabled"] and (not s["engines"] or engine in s["engines"])]
                if not skills:
                    raise ValueError("此草稿没有适用于所选引擎的已启用 Skill。")
            declared_caps: dict[str, dict] = {}
            if doc["kind"] == "expert":
                for cid in artifact.get("capabilities", []):
                    default_fb = CAPABILITY_SPEC_MAP[cid]["fallback"] if cid in CAPABILITY_SPEC_MAP else "改用内置工具或已有素材"
                    declared_caps.setdefault(cid, {"id": cid, "required": False, "fallback": default_fb})
            for skill in skills:
                for entry in skill.get("capabilities", []):
                    cid = entry["id"]
                    existing_cap = declared_caps.get(cid)
                    if existing_cap is None:
                        declared_caps[cid] = dict(entry)
                    elif entry.get("required") and not existing_cap.get("required"):
                        declared_caps[cid] = {**existing_cap, "required": True}
            available_caps = capability_availability(
                self.services.settings,
                blender_available=bool(self.services.blender.executable()),
                library=self.services.library,
            )
            mcp_meta = mcp_capability_metadata(self.services.library)
            capability_warnings = []
            for cid, entry in declared_caps.items():
                if (parsed := parse_mcp_capability(cid)) is not None:
                    server_id, tool = parsed
                    info = mcp_meta.get(f"mcp:{server_id}")
                    label = f"MCP · {info['name']}" if info else cid
                    if tool:
                        label = f"{label}/{tool}"
                    if not capability_is_available(available_caps, cid):
                        if entry.get("required"):
                            capability_warnings.append(f"缺少必需外部 MCP「{label}」，请先在扩展中心配置并启用。")
                        else:
                            fallback = (entry.get("fallback") or "").strip() or "改用内置工具或已有素材"
                            capability_warnings.append(f"外部 MCP「{label}」未启用，试运行将按降级方案处理（{fallback}）。")
                    else:
                        capability_warnings.append(f"试运行项目默认隔离共享 MCP；如需在测试项目中实际调用「{label}」，请在该项目工作空间设置中开启共享 MCP。")
                    continue
                if not capability_is_available(available_caps, cid):
                    spec = CAPABILITY_SPEC_MAP.get(cid)
                    label = spec["label"] if spec else cid
                    if entry.get("required"):
                        capability_warnings.append(f"缺少必需外部 API「{label}」，试运行中相关步骤可能无法执行，请先在设置中配置。")
                    else:
                        fallback = (entry.get("fallback") or "").strip() or (spec["fallback"] if spec else "降级方案")
                        capability_warnings.append(f"外部 API「{label}」未配置，试运行将按降级方案处理（{fallback}）。")
            trial_generation = None
            builtin_declared = [cid for cid in declared_caps if cid in CAPABILITY_SPEC_MAP]
            if builtin_declared:
                trial_generation = {"image": "image" in builtin_declared, "model3d": "model3d" in builtin_declared}
                for key in ("sfx", "music", "tts", "video"):
                    if key in builtin_declared:
                        trial_generation[key] = True
            # Keep the complete trial record: do not discard request IDs and later
            # recreate an expensive run when an old request is replayed.
            if len(doc["trials"]) >= 40:
                raise ValueError("此开发项目已保留 40 次试运行，请导出并创建新的开发项目。")
            dimensions = self.services.engines[engine].dimensions
            dimension = "2d" if "2d" in dimensions else "3d"
            project = self.services.storage.create_project("试运行 · " + artifact["name"], engine, dimension,
                                                           description=body.prompt, quality="low", creation_stage="prototype")
            run_id = "run_" + hashlib.sha256(f"{identity}:{body.request_id}".encode()).hexdigest()[:32]
            trial = dict(request_id=body.request_id, project_id=project["id"], run_id=run_id, revision=doc["revision"],
                         digest=doc["digest"], prompt=body.prompt, engine=engine, at=now(), status="preparing", error="",
                         skills=[s["name"] for s in skills])
            if capability_warnings:
                trial["capability_warnings"] = capability_warnings
            doc["trials"].insert(0, trial)
            doc["trial_prompt"] = body.prompt
            self._commit(doc)
            try:
                self.services.ensure_scaffold(project["id"])
                copied = []
                for skill in skills:
                    fields = {key: skill[key] for key in SkillInput.model_fields if key in skill and key != "expected_version"}
                    saved = self.services.workspaces.save_skill(project["id"], SkillInput(**fields),
                                                               origin=dict(development_id=identity, digest=doc["digest"]))
                    copied.append(saved["id"])
                profile = None
                if doc["kind"] == "expert":
                    profile = dict(artifact, id=f"{identity}_r{doc['revision']}", version=doc["revision"],
                                   updated_at=now(), skill_ids=copied)
                run = team.start(project["id"], body.prompt, mode="team", workflow="auto", quality="low",
                                 creation_stage="prototype", skill_ids=copied, development_team=profile,
                                 generation_options=trial_generation,
                                 knowledge_enabled=False, permission_mode="ask", review_plan=True,
                                 identity=run_id,
                                 submission=dict(channel="web", request_id=body.request_id,
                                                 development_id=identity, revision=doc["revision"], digest=doc["digest"]))
                trial.update(run_id=run["id"], status=run["status"])
            except (ValueError, OSError, KeyError) as error:
                trial.update(status="failed", run_id=None, error=validation_message(error)[:1000])
            self._commit(doc)
            return self.present(doc)

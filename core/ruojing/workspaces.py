"""Project-owned context. No reference-product code or runtime dependency is used."""
import copy
import json

from pydantic import BaseModel, ConfigDict, Field

from .events import now
from .library import ALWAYS_BUDGET, LibraryConflict, SkillInput
from .skillpacks import SKILL_PRESETS, compatible_presets
from .storage import _write_json, new_id, safe_join


class WorkspacePolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    shared_skills: bool = False
    shared_memory: bool = False
    shared_knowledge: bool = False
    shared_mcps: bool = False


class WorkspaceSkillInput(SkillInput):
    # 从运行提炼的技能记录来源，便于追溯它由哪次已验收的制作沉淀而来。
    source_run_id: str | None = Field(None, pattern=r"^run_[A-Za-z0-9_]{1,64}$")


class WorkspaceUpdate(WorkspacePolicy):
    expected_version: int = Field(ge=1)
    # 不属于资料共享边界；省略时保持原值，兼容旧客户端。
    auto_dream: bool | None = None
    skill_presets: list[str] | None = None


def initial_workspace(*, legacy=False):
    return dict(schema_version=1, version=1, legacy=legacy,
                policy={key: legacy for key in WorkspacePolicy.model_fields}, skills=[], updated_at=now())


class Workspaces:
    def __init__(self, storage, library):
        self.storage, self.library = storage, library

    def path(self, pid):
        self.storage.get_project(pid)
        return safe_join(self.storage.project_dir(pid), "workspace.json")

    def get(self, pid):
        path = self.path(pid)
        # Existing projects retain their old behavior until explicitly configured.
        data = json.loads(path.read_text("utf-8")) if path.exists() else initial_workspace(legacy=True)
        return dict({"auto_dream": True, "skill_presets": [], **data}, project_id=pid)

    def save(self, pid, data):
        data = copy.deepcopy(data)
        data.pop("project_id", None)
        data.update(version=data["version"] + 1, updated_at=now(), legacy=False)
        _write_json(self.path(pid), data)
        return dict(data, project_id=pid)

    def update(self, pid, body: WorkspaceUpdate):
        with self.storage._lock:
            data = self.get(pid)
            if data["version"] != body.expected_version:
                raise LibraryConflict("工作空间已更新，请刷新后再保存")
            data["policy"] = body.model_dump(include=set(WorkspacePolicy.model_fields))
            if body.skill_presets is not None:
                added = set(body.skill_presets) - set(data["skill_presets"])
                if added - SKILL_PRESETS.keys():
                    raise ValueError("包含未知的项目技能组合")
                engine = self.storage.get_project(pid)["engine"]
                if unavailable := added - compatible_presets(engine):
                    raise ValueError(f"技能组合不适用于当前引擎 {engine}：{'、'.join(sorted(unavailable))}")
                data["skill_presets"] = list(dict.fromkeys(body.skill_presets))
            if body.auto_dream is not None:
                data["auto_dream"] = body.auto_dream
            self.check_budget(pid, data)
            return self.save(pid, data)

    def check_budget(self, pid, data):
        engine = self.storage.get_project(pid)["engine"]
        from .capabilities import ROLE_IDS, engineer_for
        from .library import ENGINEER_ROLES
        shared = [s for s in self.library.skills() if data["policy"]["shared_skills"]
                  or s["builtin"] and not s.get("plugin_id")]
        skills = [s for s in shared + data["skills"] if s["enabled"] and s["activation"] == "always"
                  and (not s["engines"] or engine in s["engines"])]
        for role in ROLE_IDS:
            if role in ENGINEER_ROLES and role != engineer_for(engine):
                continue
            if sum(len(s["instructions"]) for s in skills if not s["roles"] or role in s["roles"]) > ALWAYS_BUDGET:
                raise ValueError(f"本项目 {role} 的常驻技能超过 {ALWAYS_BUDGET} 字，请改为按需加载")

    def save_skill(self, pid, body: SkillInput, identity=None, *, origin=None, data=None):
        with self.storage._lock:
            data = self.get(pid) if data is None else copy.deepcopy(data)
            old = next((s for s in data["skills"] if s["id"] == identity), None)
            if identity and old is None:
                raise KeyError(identity)
            source = getattr(body, "source_run_id", None)
            if source and self.storage.find_run(source)["project_id"] != pid:
                raise ValueError("技能来源必须是本项目的运行")
            if old and body.expected_version != old["version"]:
                raise LibraryConflict("项目技能已更新，请刷新后再保存")
            if not old and len(data["skills"]) >= 100:
                raise ValueError("每个项目最多保存 100 个专属技能")
            stamp = now()
            skill = dict(body.model_dump(exclude={"expected_version", "source_run_id"}), id=identity or new_id("wsk"),
                         project_id=pid, builtin=False, version=old["version"] + 1 if old else 1,
                         created_at=old["created_at"] if old else stamp, updated_at=stamp)
            if source or (old and old.get("source_run_id")):
                skill["source_run_id"] = source or old["source_run_id"]
            if origin:
                skill["origin"] = copy.deepcopy(origin)
            if old:
                data.setdefault("skill_versions", {}).setdefault(identity, []).append(copy.deepcopy(old))
            data["skills"] = [s for s in data["skills"] if s["id"] != identity] + [skill]
            self.check_budget(pid, data)
            self.save(pid, data)
            return skill

    def delete_skill(self, pid, identity, version):
        with self.storage._lock:
            data = self.get(pid)
            old = next((s for s in data["skills"] if s["id"] == identity), None)
            if old is None:
                raise KeyError(identity)
            if old["version"] != version:
                raise LibraryConflict("项目技能已更新，请刷新后再删除")
            data.setdefault("skill_versions", {}).setdefault(identity, []).append(copy.deepcopy(old))
            data["skills"] = [s for s in data["skills"] if s["id"] != identity]
            self.save(pid, data)

    def skill_versions(self, pid, identity):
        with self.storage._lock:
            data = self.get(pid)
            current = next((s for s in data["skills"] if s["id"] == identity), None)
            versions = data.get("skill_versions", {}).get(identity, []) + ([current] if current else [])
            if not versions:
                raise KeyError(identity)
            return copy.deepcopy(versions)

    def restore_skill(self, pid, identity, version, expected_version):
        with self.storage._lock:
            historical = next((s for s in self.skill_versions(pid, identity) if s["version"] == version), None)
            if historical is None:
                raise KeyError(version)
            body = WorkspaceSkillInput(**{k: v for k, v in historical.items() if k in WorkspaceSkillInput.model_fields},
                                       expected_version=expected_version)
            return self.save_skill(pid, body, identity, origin={"restored_from": version, "actor": "user"})

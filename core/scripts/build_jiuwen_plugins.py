"""Build two independent Agentic Hub native plugins without reading any workspace data."""
import hashlib
import io
import json
import pprint
import re
import sys
import zipfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "integrations/openjiuwen-plugins"
VERSION = "0.1.0"
PRODUCTS = ("gamemind", "skilllab")
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "core"))


def obj(fields, optional=()):
    return {"type": "object", "properties": fields, "required": [k for k in fields if k not in optional],
            "additionalProperties": False}


def seq(item, maximum):
    return {"type": "array", "items": item, "minItems": 1, "maxItems": maximum}


def identifier(prefix, pattern="[a-f0-9]{12}"):
    return {"type": "string", "pattern": "^" + prefix + "_" + pattern + "$"}


TEXT = {"type": "string", "minLength": 1, "maxLength": 128}
BOOL = {"type": "boolean"}
CONFIRM = {"type": "boolean", "const": True, "description": "Only true after the user authorizes this action."}
PROJECT = identifier("prj", "[A-Za-z0-9_]+")
CANDIDATE = identifier("evo")
SKILL = identifier("wsk", "[A-Za-z0-9_]+")
WORLD = "/world-model"
WORK = "/workspace"
CANDIDATES = WORK + "/skill-candidates"
ITEM = CANDIDATES + "/{candidate_id}"
SKILLS = WORK + "/skills"
PATH = "/api/projects/{project_id}"


def _offline(product):
    if product == "gamemind":
        count = {"type": "integer", "minimum": 0, "maximum": 10**9}
        positive = {**count, "minimum": 1}
        speed = {"type": "number", "minimum": 0, "maximum": 10**6}
        rules = {"oneOf": [
            obj(dict(hp=positive, power=count, armor=count, delay_ms=count, interval_ms=positive)),
            obj(dict(lift=speed, gravity={**speed, "minimum": 0.000001}, vx=speed)),
            obj(dict(stock=count, cost=count, uses=count)),
        ]}
        state = {"type": "object", "minProperties": 1, "maxProperties": 60,
                 "additionalProperties": {"type": ["string", "number", "boolean", "null"], "maxLength": 300}}
        return {
            "mind_simulate": obj(dict(baseline=rules, variant=rules)),
            "mind_trace": obj(dict(initial=state, steps=seq(obj(dict(action=TEXT, state=state)), 64))),
        }
    checks = {"type": "object", "minProperties": 1, "maxProperties": 100,
              "additionalProperties": {"type": ["boolean", "null"]}}
    pair = obj(dict(task=TEXT, repeat={"type": "integer", "minimum": 1}, same_conditions=BOOL,
                    skill_used=BOOL, baseline=checks, candidate=checks), optional=("repeat",))
    return {"lab_compare": obj(dict(pairs=seq(pair, 100)))}


def _routes(product):
    """Each entry fixes one Core route, request model, execution budget and confirmation requirement."""
    if product == "gamemind":
        from ruojing.tuning_forecast import ForecastRequest
        from ruojing.tuning_impact import TuningImpactRequest
        from ruojing.world_bindings import WorldBindingsRequest, WorldExperimentRequest
        from ruojing.world_rules import WorldRulesRequest
        from ruojing.world_source import WorldSourceRequest

        return {
            "mind_world": (WORLD, None, 45, False),
            "mind_rules": (WORLD + "/rules", WorldRulesRequest, 90, False),
            "mind_bindings": (WORLD + "/bindings", WorldBindingsRequest, 90, False),
            "mind_source": (WORLD + "/source", WorldSourceRequest, 180, False),
            "mind_impact": ("/game-mind/impact", TuningImpactRequest, 90, False),
            "mind_forecast": ("/game-mind/forecast", ForecastRequest, 90, False),
            "mind_experiment": (WORLD + "/experiment", WorldExperimentRequest, 240, True),
        }
    from ruojing.library_api import SkillRestore
    from ruojing.skilldev import CandidateAction, CandidateInput, EvaluationInput
    from ruojing.workspace_api import DistillInput, FailureCandidateInput

    return {
        "lab_skills": (WORK, None, 30, False),
        "lab_failures": (WORK + "/failure-patterns", None, 45, False),
        "lab_from_failure": (WORK + "/failure-patterns/{pattern_id}/candidate", FailureCandidateInput, 45, True),
        "lab_distill": (SKILLS + "/distill", DistillInput, 180, True),
        "lab_create": (CANDIDATES, CandidateInput, 30, True),
        "lab_candidates": (CANDIDATES, None, 30, False),
        "lab_evaluate": (ITEM + "/evaluate", EvaluationInput, 60, True),
        "lab_resume": (ITEM + "/resume", CandidateAction, 60, True),
        "lab_report": (ITEM + "/report", None, 60, False),
        "lab_publish": (ITEM + "/publish", CandidateAction, 60, True),
        "lab_versions": (SKILLS + "/{skill_id}/versions", None, 30, False),
        "lab_restore": (SKILLS + "/{skill_id}/restore", SkillRestore, 30, True),
    }


def catalog(product):
    schemas = _offline(product)
    endpoints = {}
    ids = {"project_id": PROJECT, "candidate_id": CANDIDATE, "pattern_id": identifier("fp", "[a-f0-9]{24}"),
           "skill_id": SKILL}
    optional = {"mind_world": {"node_id": {**TEXT, "maxLength": 256}, "offset": {"type": "integer", "minimum": 0}},
                "lab_report": {"evaluation_id": identifier("eval")}, "lab_candidates": {"candidate_id": CANDIDATE}}
    for name, (suffix, model, timeout, confirm) in _routes(product).items():
        path = PATH + suffix
        keys = re.findall(r"{(\w+)}", path)
        schema = model.model_json_schema() if model else obj({})
        schema["properties"] = {**{k: ids[k] for k in keys}, **schema["properties"], **optional.get(name, {})}
        schema["required"] = keys + schema.get("required", [])
        if confirm:
            schema["properties"]["confirmed"] = CONFIRM
            schema["required"].append("confirmed")
        if name == "lab_evaluate":
            schema["required"].extend(["repeat", "max_requests", "max_run_tokens", "timeout"])
        if name == "lab_distill":
            schema["properties"]["run_id"] = identifier("run", "[a-f0-9]{12,32}")
        schemas[name] = schema
        endpoints[name] = ("POST" if model else "GET", path, keys, timeout)
    return schemas, endpoints


def _bilingual(values):
    zh, en = values
    return {"zh": zh, "en": en}


def _module(product, specs):
    # A standalone module lets the native loader import the plugin from any installation path.
    schemas, endpoints = catalog(product)
    if schemas.keys() != specs.keys():
        raise ValueError("工具说明与接口清单不一致")
    parts = [(SOURCE / "runtime.py").read_text("utf-8"), (SOURCE / product / "analysis.py").read_text("utf-8"),
             "SCHEMAS = " + pprint.pformat(schemas, width=110, sort_dicts=False),
             "ENDPOINTS = " + pprint.pformat(endpoints, width=110, sort_dicts=False)]
    tools = []
    for name, (title, desc) in specs.items():
        cls = "".join(word.capitalize() for word in name.split("_"))
        tools.append({"file": "./tools.py", "class": cls, "display_name": _bilingual(title),
                      "display_description": _bilingual(desc)})
        parts.append(f'''class {cls}(Tool):
    def __init__(self):
        super().__init__(ToolCard(id={name!r}, name={name!r}, description={desc[0]!r},
                                  input_params={{"type": "object", **SCHEMAS[{name!r}]}}))

    async def invoke(self, inputs, **kwargs):
        return await _invoke({name!r}, inputs)

    async def stream(self, inputs, **kwargs):
        yield await self.invoke(inputs, **kwargs)
''')
    source = "\n\n".join(parts)
    compile(source, "tools.py", "exec")
    return source.encode(), tools


def build_package(product):
    if product not in PRODUCTS:
        raise ValueError(product)
    slug = "ruojing-" + product
    folder = SOURCE / product
    spec = json.loads((folder / "catalog.json").read_bytes())
    prompts = [_bilingual(p) for p in spec["prompts"]]
    files = {}
    files["tools.py"], tools = _module(product, spec["tools"])
    directory = f"skills/{slug}"
    for filename in ("SKILL.md", "references/examples.md"):
        files[f"{directory}/{filename}"] = (folder / directory / filename).read_bytes()
    meta = yaml.safe_load(files[f"{directory}/SKILL.md"].decode().split("---", 2)[1])
    if meta["name"] != slug or not meta["description"]:
        raise ValueError("技能名称和目录不符")
    native = {
        "id": slug, "version": VERSION, "package_type": "plugin", "source": "local", "category": "Engineering",
        "name": spec["title"][0], "description": spec["description"][0],
        "display_name": _bilingual(spec["title"]), "display_description": _bilingual(spec["description"]),
        "tags": [_bilingual(tag) for tag in spec["tags"]], "avatar": "avatars/ruojing.png",
        "default_init_input": prompts[0], "quick_inputs": prompts,
        "skills": [{"dir": "./" + directory, "mode": "auto_list"}], "tools": tools,
    }
    hub = {"name": slug, "version": VERSION, "runtime": {"type": "agent-plugin"},
           "display_name": native["name"], "description": native["description"],
           "metadata": {"author": "若境 RuoJing contributors", "tags": [t["zh"] for t in native["tags"]]}}
    rows = "\n".join(f"| `{name}` | {desc[0]} |" for name, (_, desc) in spec["tools"].items())
    files["README.md"] = (f"# {native['name']}\n\n{native['description']}\n\n"
                          f"[工作流程]({directory}/SKILL.md) · [可复核的例子]({directory}/references/examples.md)\n\n"
                          f"> {prompts[0]['zh']}\n\n## 工具\n\n| 名称 | 说明 |\n| --- | --- |\n{rows}\n\n"
                          + (SOURCE / "setup.md").read_text("utf-8")).encode()
    files["manifest.json"] = (json.dumps(native, ensure_ascii=False, indent=2) + "\n").encode()
    files[native["avatar"]] = (ROOT / "web/public/logo.png").read_bytes()
    files["LICENSE"] = (ROOT / "LICENSE").read_bytes()
    files["NOTICE"] = (spec["title"][1] + "\nCopyright 2026 若境 RuoJing contributors\nApache-2.0\n"
                       "https://atomgit.com/xiaofengxi/RuoJing\n").encode()
    entries = {"plugin.yaml": yaml.safe_dump(hub, allow_unicode=True, sort_keys=False).encode()}
    entries.update({slug + "/" + key: data for key, data in files.items()})
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for key, data in sorted(entries.items()):
            item = zipfile.ZipInfo(f"{slug}-{VERSION}/{key}", date_time=(2026, 1, 1, 0, 0, 0))
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            archive.writestr(item, data, compress_type=zipfile.ZIP_DEFLATED)
            if item.file_size > 50 * item.compress_size:
                raise ValueError(f"超过 Agentic Hub 单文件压缩比上限 {key}")
    return stream.getvalue()


if __name__ == "__main__":
    for product in PRODUCTS:
        raw = build_package(product)
        target = ROOT / "dist/openjiuwen" / f"ruojing-{product}-{VERSION}.zip"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
        print(f"{target}\nSHA-256 {hashlib.sha256(raw).hexdigest()}")

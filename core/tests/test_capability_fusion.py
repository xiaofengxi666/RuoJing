"""Tests for Skill & Expert external API capability fusion across registry, runtime, tools, and development."""
import asyncio
import io
import json
import zipfile

import httpx
import pytest

from conftest import FakeModel, reply
from test_api import client
from ruojing.capabilities import CAPABILITY_IDS, SkillCapability, TeamInput
from ruojing.capability_status import capability_availability, capability_summary, snapshot as capability_snapshot
from ruojing.development import DraftCreate, DraftFromProject, DraftGenerate, DraftSave, DraftTrial
from ruojing.library import SkillInput
from ruojing.runtime.agent import Agent
from ruojing.runtime.creation_policy import creator_role
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, registry
from ruojing.skill_context import request_skill_inputs, skill_section
from ruojing.skillhub import SkillHubExport, export_skill_package
from ruojing.tools.builtin import UseSkillArgs, use_skill
from ruojing.workspaces import WorkspaceUpdate


def test_capability_inventory_covers_all_external_apis_and_hunyuan_opt_in(services):
    svc = services(lambda *_: reply())
    avail = capability_availability(svc.settings, blender_available=False)
    assert set(avail) == set(CAPABILITY_IDS)
    assert all(value is False for value in avail.values())

    # Configure image, sfx, tts, video, and tripo 3D
    svc.settings.update({
        "image": {"default": "openai", "openai": {"api_key": "sk-img", "base_url": "https://img.test/v1", "model": "gpt-image-1"}},
        "model3d": {"default": "tripo", "tripo": {"api_key": "sk-3d"}},
        "game_audio": {"sfx": {"base_url": "https://sfx.test/gen", "api_key": "sk-sfx", "model": "sfx-v1"}},
        "tts": {"default": "fishaudio", "fishaudio": {"base_url": "https://tts.test", "api_key": "sk-tts", "model": "s2.1-pro", "voice": ""}},
        "video": {"default": "openai", "openai": {"base_url": "https://vid.test/v1", "api_key": "sk-vid", "model": "sora-2"}},
    })
    avail = capability_availability(svc.settings, blender_available=True)
    assert avail == {"image": True, "model3d": True, "blender": True, "sfx": True, "music": False, "tts": True, "video": True}

    summary = {item["id"]: item for item in capability_summary(svc)}
    assert summary["image"]["configured"] and summary["image"]["roles"] == ["artist"]
    assert summary["model3d"]["configured"] and "generate_3d_model" in summary["model3d"]["tools"]
    assert summary["sfx"]["configured"] and not summary["music"]["configured"]
    assert summary["tts"]["configured"] and summary["video"]["configured"]

    snap = capability_snapshot(svc)
    ids = {row["id"] for row in snap["capabilities"]}
    assert {"game_audio.sfx", "game_audio.music", "tts.fishaudio", "video.openai"} <= ids
    builtins_summary = [item for item in snap["summary"] if item.get("source") == "builtin"]
    assert len(builtins_summary) == len(CAPABILITY_IDS)


@pytest.mark.parametrize(("capability", "default", "alternative", "config"), [
    ("model3d", "tripo", "meshy", {"api_key": "test-key"}),
    ("model3d", "tripo", "hunyuan3d_local", {"base_url": "http://127.0.0.1:8081"}),
    ("tts", "fishaudio", "minimax", {"api_key": "test-key"}),
    ("video", "openai", "kling", {"api_key": "test-key"}),
])
def test_capability_readiness_tracks_the_selected_provider(services, capability, default, alternative, config):
    svc = services(lambda *_: reply())
    svc.settings.update({capability: {"default": default, alternative: config}})
    before = next(item for item in capability_summary(svc) if item["id"] == capability)
    assert not before["configured"]
    assert before["provider"] is None

    svc.settings.update({capability: {"default": alternative}})
    after = next(item for item in capability_summary(svc) if item["id"] == capability)
    assert after["configured"]
    assert after["provider"]


def test_skill_and_team_capability_validation_crud_and_export(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        skill_body = {
            "name": "原画精灵生图方法",
            "description": "使用生图 API 输出统一样式的角色精灵。",
            "instructions": "先读 STYLE.md，再调用 generate_image 与 prepare_sprite。",
            "roles": ["artist"],
            "engines": ["web", "godot"],
            "activation": "on_demand",
            "capabilities": [{"id": "image", "required": True, "fallback": "改用 CC0 素材库"}],
        }
        created = http.post("/api/skills", json=skill_body)
        assert created.status_code == 201, created.text
        saved_skill = created.json()
        assert saved_skill["capabilities"] == [{"id": "image", "required": True, "fallback": "改用 CC0 素材库"}]

        # Duplicate capability rejected
        dup = http.post("/api/skills", json={**skill_body, "capabilities": [{"id": "image"}, {"id": "image"}]})
        assert dup.status_code == 422
        # Unknown capability rejected
        bad = http.post("/api/skills", json={**skill_body, "capabilities": [{"id": "unknown_api"}]})
        assert bad.status_code == 422

        # Team capabilities CRUD & dedup
        team_body = {
            "name": "AI 美术与音效组",
            "description": "融合生图与音效 API 的制作组",
            "engine": "web",
            "instructions": "按风格统一制作资产。",
            "members": [{"role": r, "instructions": ""} for r in ("producer", "artist", "sound_designer", "web_engineer", "playtester", "qa")],
            "skill_ids": [saved_skill["id"]],
            "capabilities": ["image", "sfx", "image"],
        }
        team_res = http.post("/api/teams", json=team_body)
        assert team_res.status_code == 201, team_res.text
        assert team_res.json()["capabilities"] == ["image", "sfx"]

        # SkillHub export includes abstract capabilities metadata without secrets
        http.put("/api/settings", json={"image": {"openai": {"api_key": "secret-image-key"}}})
        pkg = export_skill_package(SkillHubExport(
            slug="artist-sprite-gen",
            author="测试作者",
            version="1.0.0",
            skill=SkillInput(**skill_body),
        ))
        with zipfile.ZipFile(io.BytesIO(pkg)) as archive:
            skill_md = archive.read("artist-sprite-gen/SKILL.md").decode("utf-8")
        assert "ruojing-capabilities:" in skill_md
        assert "image" in skill_md
        assert "secret-image-key" not in skill_md


def test_skill_recipient_preflight_matches_submission_without_generation_bindings(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        svc = http.app.state.services
        pid = svc.storage.create_project('技能接手人', 'web', '2d')['id']
        run_url = f'/api/projects/{pid}/runs'
        preview_url = '/api/capabilities/creation'
        for selection in [dict(expert_roles=['web_engineer', 'qa'], skill_ids=['game-art']),
                          dict(production_route='html', skill_ids=['game-modeling']),
                          dict(workflow='direct', skill_ids=['game-art'])]:
            preview = http.post(preview_url, json=dict(project_id=pid, engine='web', **selection))
            assert preview.status_code == 422 and '没有适用的专家' in preview.text
            launch = http.post(run_url, json=dict(prompt='调整界面', mode='team', **selection))
            assert launch.status_code == 400 and '没有适用的专家' in launch.text
        assert http.get(run_url).json() == []
        for scope in [dict(mode='agent'), dict(mode='expert', role='artist'), dict(mode='auto', expert_roles=['designer'])]:
            response = http.post(preview_url, json=dict(project_id=pid, engine='web', skill_ids=['game-art'], **scope))
            assert response.status_code == 200 and response.json() == []
        direct = dict(engine='web', workflow='direct', skill_ids=['game-qa'])
        for reviewer in ['qa', 'playtester']:
            assert http.post(preview_url, json={**direct, 'expert_roles': ['web_engineer', reviewer]}).status_code == 200
        assert http.post(preview_url, json={**direct, 'expert_roles': ['web_engineer']}).status_code == 422
        engine_only = dict(engine='godot', workflow='default', production_route='engine')
        assert http.post(preview_url, json=dict(**engine_only, skill_ids=['game-art'])).status_code == 422
        assert http.post(preview_url, json=dict(**engine_only, skill_ids=['game-qa'])).status_code == 200


def test_skill_budget_is_shared_by_one_agent_but_separate_across_experts(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        ids = [http.post('/api/skills', json=dict(name=role, description='独立岗位方法', instructions='好' * 8000,
                                                  roles=[role])).json()['id']
               for role in ['artist', 'modeler', 'designer', 'web_engineer']]
        preview = dict(engine='web', skill_ids=ids)
        url = '/api/capabilities/creation'
        assert http.post(url, json=dict(mode='team', **preview)).status_code == 200
        result = http.post(url, json=dict(mode='agent', **preview))
        assert result.status_code == 422 and '24000' in result.text


def test_creation_preflight_and_submission_respect_experts_route_and_generation_choices(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        svc = http.app.state.services
        svc.model = FakeModel(lambda *_: reply("未提交计划"))
        definition = {
            "name": "道具参考原画与音效",
            "description": "生成道具原画，缺少音效服务时使用合成音效。",
            "instructions": "原画师生成参考图，音效师制作拾取音效。",
            "roles": ["artist", "sound_designer"],
            "capabilities": [{"id": "image", "required": True}, {"id": "sfx", "fallback": "使用 WebAudio 合成"}],
        }
        saved = http.post("/api/skills", json=definition).json()
        project = http.post("/api/projects", json={"name": "道具", "engine": "web", "dimension": "3d"}).json()
        pid = project["id"]
        run_path = f"/api/projects/{pid}/runs"
        request = dict(skill_ids=[saved["id"]], generation_options=dict(image=False, model3d=False), production_route="auto")

        def preview(**changes):
            response = http.post("/api/capabilities/creation", json={"engine": "web", "project_id": pid, **request, **changes})
            assert response.status_code == 200, response.text
            return {row["id"]: row for row in response.json()}

        def launch(**changes):
            return http.post(run_path, json={"prompt": "做一个带拾取音效的 3D 道具", "review_plan": True, **request, **changes})

        assert preview()["image"]["reason"] == "configuration"
        assert launch().status_code == 400
        svc.settings.update({"image": {"default": "openai", "openai": {"api_key": "sk-img", "base_url": "https://img.test/v1", "model": "gpt-image-1"}}})
        assert preview()["image"]["reason"] == "disabled"
        assert launch().status_code == 400
        assert http.get(run_path).json() == []
        assert svc.model.requests == []

        enabled = dict(image=True, model3d=False)
        assert preview(generation_options=enabled, production_route="html")["image"]["reason"] == "route"
        assert preview(generation_options=enabled, expert_roles=["qa", "sound_designer"])["image"]["reason"] == "expert"
        assert launch(generation_options=enabled, expert_roles=["qa", "sound_designer"]).status_code == 400
        assert preview(generation_options=enabled, workflow="direct")["image"]["reason"] == "expert"

        preset = http.post("/api/teams", json={
            "name": "道具资产专家团", "description": "协作制作道具资产", "engine": "web",
            "members": [{"role": role} for role in ("producer", "artist", "sound_designer", "web_engineer", "qa")],
            "skill_ids": [saved["id"]],
        }).json()
        assert preview(team_id=preset["id"], skill_ids=None)["image"]["reason"] == "disabled"
        assert preview(team_id=preset["id"], skill_ids=[]) == {}
        ready = preview(generation_options=enabled)
        assert ready["image"]["status"] == "ready"
        assert ready["sfx"]["status"] == "fallback"
        assert ready["sfx"]["fallback"] == "使用 WebAudio 合成"
        response = launch(generation_options=enabled)
        assert response.status_code == 200, response.text
        run = response.json()
        assert run["generation_options"] == enabled
        assert run["context"]["capability_checks"] == list(ready.values())


def test_image_to_3d_asset_handoff_and_pickup_sound_in_web_preview(services, tmp_path, monkeypatch):
    import base64
    from pathlib import Path

    from PIL import Image

    from ruojing.playtesting import PlayScenario, run_scenario
    from ruojing.providers import model3d

    svc = services(lambda *_: pytest.fail("The fixture must not call a language model"))
    browser = svc.engines["web"].browser()
    if browser is None:
        pytest.skip("Chromium is required for the pickup scenario")
    monkeypatch.setattr(svc.blender, "executable", lambda: None)
    svc.settings.update({
        "image": {"default": "openai", "openai": {"api_key": "sk-img", "base_url": "https://img.test/v1", "model": "gpt-image-1"}},
        "model3d": {"default": "tripo", "tripo": {"api_key": "sk-3d"}},
    })
    project = svc.storage.create_project("道具拾取验收", "web", "3d")
    pid = project["id"]
    svc.ensure_scaffold(pid)
    source = io.BytesIO()
    Image.new("RGB", (128, 128), "#3764c0").save(source, "PNG")
    original_client = httpx.AsyncClient

    def image_response(request):
        assert request.url.host == "img.test" and request.url.path == "/v1/images/generations"
        return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(source.getvalue()).decode()}]})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original_client(transport=httpx.MockTransport(image_response), **kwargs))
    model_fixture = Path(model3d.__file__).resolve().parents[2] / "game_assets" / "Knight.glb"

    async def generate_model(self, *, prompt="", image=None):
        assert image and image.read_bytes() == source.getvalue()
        return model3d.GeneratedModel(model_fixture.read_bytes())

    monkeypatch.setattr(model3d.Tripo, "generate", generate_model)

    async def call_tool(role, name, args):
        context = ToolContext(svc, pid, role=role)
        ok, output = await registry.call(context, name, args, svc.roles[role].tools)
        assert ok, output.text
        return output

    async def scenario():
        art = await call_tool("artist", "generate_image", {"prompt": "Knight collectible reference", "name": "拾取道具原画"})
        image_id, = art.artifacts
        model = await call_tool("modeler", "generate_3d_model", {"image_asset_id": image_id, "name": "拾取道具"})
        model_id, = model.artifacts
        assert svc.storage.get_asset(pid, model_id)["meta"]["image_asset_id"] == image_id
        imported = await call_tool("web_engineer", "import_asset", {"asset_id": model_id, "target": "assets/models/pickup.glb"})
        assert json.loads(imported.text)["path"] == "assets/models/pickup.glb"
        assert not capability_availability(svc.settings)["sfx"]
        svc.storage.write_game_file(pid, "index.html", """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<script type="importmap">{"imports":{"three":"./vendor/three/three.module.js","three/addons/":"./vendor/three/addons/"}}</script>
<button id="pickup" disabled>拾取道具</button><script type="module" src="src/main.js"></script></html>""")
        svc.storage.write_game_file(pid, "src/main.js", """import * as THREE from 'three';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';
const state = {triangles: 0, picked: false, heard: false};
window.__ruojingInspect = () => ({...state});
const renderer = new THREE.WebGLRenderer();
renderer.setSize(320, 240);
document.body.append(renderer.domElement);
const scene = new THREE.Scene();
scene.background = new THREE.Color(0x253653);
scene.add(new THREE.HemisphereLight(0xffffff, 0x586579, 2));
const camera = new THREE.PerspectiveCamera(38, 4/3, 0.01, 10);
camera.position.set(1.5, 0.8, 2);
camera.lookAt(0, 0, 0);
const {scene: asset} = await new GLTFLoader().loadAsync('./assets/models/pickup.glb');
const bounds = new THREE.Box3().setFromObject(asset);
const scale = 1 / Math.max(...bounds.getSize(new THREE.Vector3()).toArray());
asset.scale.setScalar(scale);
asset.position.copy(bounds.getCenter(new THREE.Vector3()).multiplyScalar(-scale));
scene.add(asset);
renderer.render(scene, camera);
state.triangles = renderer.info.render.triangles;
const pickup = document.querySelector('#pickup');
pickup.disabled = false;
pickup.onclick = async () => {
  pickup.disabled = true;
  state.picked = true;
  scene.remove(asset);
  renderer.render(scene, camera);
  const audio = new AudioContext();
  await audio.resume();
  const oscillator = audio.createOscillator();
  const gain = audio.createGain();
  oscillator.connect(gain).connect(audio.destination);
  gain.gain.setValueAtTime(0.15, audio.currentTime);
  gain.gain.exponentialRampToValueAtTime(0.001, audio.currentTime + 0.14);
  oscillator.frequency.value = 660;
  oscillator.onended = () => { state.heard = audio.state === 'running'; void audio.close(); };
  oscillator.start();
  oscillator.stop(audio.currentTime + 0.16);
};""")
        replay = PlayScenario(name="导入 3D 道具并播放拾取音效", steps=[
            dict(action="wait", duration_ms=800, label="3D 模型已渲染",
                 expect=dict(area="progress", path="triangles", operator="greater_than", value=0)),
            dict(action="click", selector="#pickup", label="实际拾取", expect=dict(area="controls", path="picked", value=True)),
            dict(action="wait", duration_ms=500, label="WebAudio 完成合成播放", expect=dict(area="progress", path="heard", value=True)),
        ])
        result = await run_scenario(browser, svc.storage.game_dir(pid), tmp_path / "pickup", replay)
        assert result["ok"], (result["errors"], result["checks"])

    asyncio.run(scenario())


def test_runtime_prompts_and_use_skill_reflect_live_capability_state(services):
    svc = services(lambda *_: reply("完成"))
    svc.settings.update({
        "image": {"default": "openai", "openai": {"api_key": "sk-img", "base_url": "https://img.test/v1", "model": "gpt-image-1"}},
    })
    art_skill = svc.library.save("skills", SkillInput(
        name="角色立绘生图流",
        description="原画师调用生图并去底",
        instructions="调用 generate_image 输出角色立绘。",
        roles=["artist"],
        engines=["web"],
        activation="on_demand",
        capabilities=[
            SkillCapability(id="image", required=False, fallback="复用内置 CC0 角色图"),
            SkillCapability(id="sfx", required=False, fallback="改用 WebAudio 合成"),
        ],
    ))
    profile = svc.library.save("teams", TeamInput(
        name="原画协作组",
        description="原画师联动生图",
        engine="web",
        instructions="优先使用真实原画。",
        members=[{"role": r, "instructions": ""} for r in ("producer", "artist", "web_engineer", "playtester", "qa")],
        skill_ids=[],
        capabilities=["image", "sfx"],
    ))
    project = svc.storage.create_project("融合测试", "web", "2d")
    ws = svc.workspaces.get(project["id"])
    svc.workspaces.update(project["id"], WorkspaceUpdate(
        expected_version=ws["version"], shared_skills=True, shared_memory=False, shared_knowledge=False, shared_mcps=False,
    ))

    async def main():
        team = Team(svc)
        run = team.start(project["id"], "制作主角立绘与点击音效", mode="team", team_id=profile["id"],
                         generation_options={"image": True, "model3d": False})
        try:
            assert run["context"]["capabilities"]["image"] is True
            assert run["context"]["capabilities"]["sfx"] is False
            producer_sys = team._system(svc.roles["producer"], project, run)
            assert "# 团队融合的外部 API 能力" in producer_sys
            assert "AI 图像生成（image）：已配置" in producer_sys
            assert "AI 音效生成（sfx）：未配置" in producer_sys
            assert "角色立绘生图流" in producer_sys and "AI 图像生成（可选·已配置）" in producer_sys

            artist_sys = team._system(svc.roles["artist"], project, run)
            assert "AI 图像生成（可选·已配置）" in artist_sys
            assert "AI 音效生成（可选·未配置）" in artist_sys

            # use_skill appends live API capability & fallback guidance while preserving request_skill_inputs detection
            ctx = team._ctx(run, "art_task", "artist")
            text = await use_skill(ctx, UseSkillArgs(skill_id=art_skill["id"]))
            assert "### 融合外部 API 能力与降级指引" in text
            assert "generate_image" in text
            assert "改用 WebAudio 合成" in text
            assert skill_section(art_skill) in text
            matched = request_skill_inputs(run["context"], "artist", [
                {"role": "assistant", "content": "", "tool_calls": [
                    {"id": "c1", "function": {"name": "use_skill", "arguments": json.dumps({"skill_id": art_skill["id"]})}}
                ]},
                {"role": "tool", "tool_call_id": "c1", "content": text},
            ])
            assert matched == [{"skill_id": art_skill["id"], "version": art_skill["version"], "via": "tool"}]
        finally:
            await team.cancel(run["id"])

    asyncio.run(main())


def test_generation_options_gate_audio_tts_video_and_cross_engine_audio(services, monkeypatch):
    svc = services(lambda *_: pytest.fail("不应调用 LLM"))
    project = svc.storage.create_project("跨引擎音频", "godot", "2d")
    wav_bytes = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 32
    mp4_bytes = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 32

    svc.settings.update({
        "game_audio": {
            "sfx": {"base_url": "https://audio.test/sfx", "api_key": "k-sfx", "model": "sfx-1"},
            "music": {"base_url": "https://audio.test/music", "api_key": "k-bgm", "model": "bgm-1"},
        },
        "video": {"default": "openai", "openai": {"base_url": "https://video.test/v1", "api_key": "k-vid", "model": "sora-2"}},
    })

    # Generation options block disabled media tools
    ctx_off = ToolContext(svc, project["id"], role="agent", state={
        "generation_options": {"image": False, "model3d": False, "sfx": False, "music": False, "tts": False, "video": False},
    })
    agent_off = Agent(creator_role(svc.roles, "godot"), svc.model, registry, ctx_off, system="测试")
    for blocked_tool in ("generate_image", "generate_3d_model", "generate_game_audio", "generate_speech", "generate_video"):
        assert blocked_tool not in agent_off.allowed_tools
        ok, out = asyncio.run(registry.call(ctx_off, blocked_tool, {}, [blocked_tool]))
        assert not ok and out.error_code == "PERMISSION_DENIED"

    # Partially disabling sfx still allows music, while denying sfx
    original_client = httpx.AsyncClient
    def handler(req: httpx.Request):
        if req.url.host == "audio.test":
            return httpx.Response(200, headers={"Content-Type": "audio/wav"}, content=wav_bytes)
        if req.url.host == "video.test" and req.method == "POST":
            return httpx.Response(200, json={"id": "vid_job_1", "status": "completed"})
        if req.url.host == "video.test" and req.url.path.endswith("/content"):
            return httpx.Response(200, content=mp4_bytes)
        return httpx.Response(404)

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original_client(transport=httpx.MockTransport(handler), **kw))

    ctx_partial = ToolContext(svc, project["id"], role="sound_designer", state={
        "generation_options": {"image": True, "model3d": True, "sfx": False, "music": True, "video": True},
    })
    ok_sfx, out_sfx = asyncio.run(registry.call(ctx_partial, "generate_game_audio",
                                                {"kind": "sfx", "prompt": "button click", "seconds": 1},
                                                ["generate_game_audio"]))
    assert not ok_sfx and out_sfx.error_code == "PERMISSION_DENIED"

    ok_music, out_music = asyncio.run(registry.call(ctx_partial, "generate_game_audio",
                                                    {"kind": "music", "prompt": "calm menu loop", "seconds": 4, "name": "menu_bgm"},
                                                    ["generate_game_audio"]))
    assert ok_music, out_music.text
    assert len(out_music.artifacts) == 1

    # generate_video works for artist on any engine
    ctx_vid = ToolContext(svc, project["id"], role="artist", state={
        "generation_options": {"image": True, "model3d": True, "video": True},
    })
    ok_vid, out_vid = asyncio.run(registry.call(ctx_vid, "generate_video",
                                                {"prompt": "hero walks into neon tavern", "size": "1280x720", "seconds": 5, "name": "intro"},
                                                ["generate_video"]))
    assert ok_vid, out_vid.text
    asset = svc.storage.get_asset(project["id"], out_vid.artifacts[0])
    assert asset["kind"] == "video" and asset["source"] == "video.openai"


def test_development_catalog_generation_trial_and_distillation_fuse_capabilities(services):
    svc = services(lambda *_: reply())
    svc.settings.update({
        "image": {"default": "openai", "openai": {"api_key": "sk-img", "base_url": "https://img.test/v1", "model": "gpt-image-1"}},
    })
    dev = svc.development
    catalog = dev.catalog()
    caps = {item["id"]: item for item in catalog["capabilities"]}
    assert caps["image"]["configured"] is True and caps["sfx"]["configured"] is False
    artist_role = next(role for role in catalog["roles"] if role["id"] == "artist")
    assert "generate_image" in artist_role["tools"] and "generate_video" in artist_role["tools"]

    doc = dev.create(DraftCreate(kind="skill"))
    generated = {
        **doc["artifact"],
        "name": "原画与音效融合技能",
        "roles": ["artist", "sound_designer"],
        "capabilities": [
            {"id": "image", "required": False, "fallback": "使用 CC0 素材"},
            {"id": "sfx", "required": True, "fallback": "WebAudio 合成"},
        ],
    }
    model = FakeModel(lambda *_: reply(json.dumps(dict(
        artifact=generated,
        summary="已融合 AI 图像生成与 AI 音效生成能力。",
        trial_prompt="制作一张角色立绘并生成点击音效。",
    ), ensure_ascii=False)))
    svc.model = model

    async def scenario():
        started = dev.generate(doc["id"], DraftGenerate(expected_version=doc["version"],
                                                        prompt="融合生图与音效 API", request_id="cap-gen-1"))
        await dev._jobs[doc["id"]]
        finished = dev.get(doc["id"])
        assert finished["artifact"]["capabilities"] == generated["capabilities"]
        assert '"capabilities":' in model.requests[0]["messages"][0]["content"]
        assert '"generate_image"' in model.requests[0]["messages"][0]["content"]

        team = Team(svc)
        try:
            checks = {check.id: check for check in dev.trial_capabilities(doc["id"], "web", False)}
            assert checks["image"].status == "ready"
            assert checks["sfx"].status == "blocked"
            projects_before = svc.storage.list_projects()
            with pytest.raises(ValueError, match="AI 音效生成"):
                dev.trial(doc["id"], DraftTrial(expected_version=finished["version"], prompt="测试角色贴图与音效",
                                                engine="web", request_id="cap-trial-1"), team)
            assert dev.get(doc["id"])["trials"] == []
            assert svc.storage.list_projects() == projects_before
            optional = {**finished["artifact"], "capabilities": [generated["capabilities"][0],
                        {**generated["capabilities"][1], "required": False}]}
            finished = dev.save(doc["id"], DraftSave(expected_version=finished["version"], artifact=optional))
            trial_doc = dev.trial(doc["id"], DraftTrial(
                expected_version=finished["version"], prompt="测试角色生图与音效", engine="web", request_id="cap-trial-1",
            ), team)
            trial = trial_doc["trials"][0]
            assert trial["run_id"]
            # sfx is unconfigured -> warning recorded; image is configured -> no image warning
            assert len(trial.get("capability_warnings", [])) == 1
            assert "AI 音效生成" in trial["capability_warnings"][0]
            run = team.get(trial["run_id"])
            assert run["generation_options"] == {"image": True, "model3d": False, "sfx": True}
        finally:
            await team.shutdown()
        await dev.shutdown()

    asyncio.run(scenario())

    # Project distillation detects APIs used by project assets
    src_project = svc.storage.create_project("含素材项目", "web", "2d")
    img_path = svc.storage.new_asset_path(src_project["id"], "image", ".png", "hero")
    img_path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)
    svc.storage.add_asset(src_project["id"], "image", img_path, name="hero", source="openai")
    sfx_path = svc.storage.new_asset_path(src_project["id"], "audio", ".wav", "click")
    sfx_path.write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 16)
    svc.storage.add_asset(src_project["id"], "audio", sfx_path, name="click", source="game_audio", meta={"kind": "sfx"})

    distilled_skill = dev.from_project(DraftFromProject(project_id=src_project["id"], kind="skill", request_id="distill-skill-1"))
    assert [c["id"] for c in distilled_skill["artifact"]["capabilities"]] == ["image", "sfx"]
    distilled_expert = dev.from_project(DraftFromProject(project_id=src_project["id"], kind="expert", request_id="distill-expert-1"))
    assert distilled_expert["artifact"]["capabilities"] == ["image", "sfx"]


def test_mcp_capabilities_fusion_security_workspace_boundary_and_trial(tmp_path, monkeypatch, services):
    from ruojing.capabilities import MCPInput, validate_capability_id
    from ruojing.runtime.production_routes import route_task_error

    # Validation & normalization
    assert validate_capability_id("mcp:suno-api") == "mcp:suno-api"
    assert validate_capability_id("mcp:suno-api/*") == "mcp:suno-api"
    assert validate_capability_id("mcp:suno-api/generate_song") == "mcp:suno-api/generate_song"
    for bad in ("mcp:", "mcp:../escape", "mcp:a/b/c", "mcp:has space", "unknown_api"):
        with pytest.raises(ValueError):
            validate_capability_id(bad)

    # HTTP status & catalog never leak MCP headers/env secrets
    with client(tmp_path, monkeypatch) as http:
        created_mcp = http.post("/api/extensions/mcp", json={
            "name": "自定义音乐服务",
            "description": "通过 HTTP MCP 生成配乐",
            "enabled": True,
            "trusted": False,
            "transport": "http",
            "url": "https://music.mcp.test/rpc",
            "headers": {"Authorization": "Bearer super-secret-mcp-token"},
            "roles": ["sound_designer"],
        })
        assert created_mcp.status_code == 201, created_mcp.text
        mcp_id = created_mcp.json()["id"]
        mcp_cap = f"mcp:{mcp_id}"
        mcp_tool_cap = f"mcp:{mcp_id}/compose_bgm"

        status_res = http.get("/api/capabilities/status")
        assert status_res.status_code == 200
        assert "super-secret-mcp-token" not in status_res.text
        status_json = status_res.json()
        mcp_row = next(item for item in status_json["capabilities"] if item["id"] == mcp_cap)
        assert mcp_row["kind"] == "mcp" and mcp_row["configured"] is True
        summary_row = next(item for item in status_json["summary"] if item["id"] == mcp_cap)
        assert summary_row["source"] == "mcp" and summary_row["roles"] == ["sound_designer"]

        dev_catalog = http.get("/api/development/catalog")
        assert dev_catalog.status_code == 200 and "super-secret-mcp-token" not in dev_catalog.text
        assert any(item["id"] == mcp_cap and item["configured"] for item in dev_catalog.json()["capabilities"])

        # Skill & Team accept tool-scoped MCP capability
        skill_res = http.post("/api/skills", json={
            "name": "MCP 配乐生成",
            "description": "使用外部 MCP 配乐工具",
            "instructions": "调用 compose_bgm 生成背景音乐。",
            "roles": ["sound_designer"],
            "engines": ["web"],
            "capabilities": [{"id": mcp_tool_cap, "required": False, "fallback": "改用 WebAudio"}],
        })
        assert skill_res.status_code == 201, skill_res.text
        assert skill_res.json()["capabilities"][0]["id"] == mcp_tool_cap

        team_res = http.post("/api/teams", json={
            "name": "MCP 音频团队",
            "description": "融合自定义 MCP 音乐服务的团队",
            "engine": "web",
            "instructions": "使用扩展配乐。",
            "members": [{"role": r, "instructions": ""} for r in ("producer", "sound_designer", "web_engineer", "playtester", "qa")],
            "capabilities": [mcp_tool_cap],
        })
        assert team_res.status_code == 201, team_res.text
        assert team_res.json()["capabilities"] == [mcp_tool_cap]

    # Runtime workspace shared_mcps boundary + prompt guidance + route enforcement + trial isolation
    svc = services(lambda *_: reply("完成"))
    server = svc.library.save("mcps", MCPInput(
        name="Suno 音频桥",
        description="生成游戏音乐",
        enabled=True,
        trusted=False,
        transport="http",
        url="https://suno.mcp.test/rpc",
        roles=["sound_designer"],
    ))
    mcp_tool_cap = f"mcp:{server['id']}/compose_bgm"
    mcp_skill = svc.library.save("skills", SkillInput(
        name="外部 MCP 配乐",
        description="通过 Suno MCP 生成音乐",
        instructions="先 mcp_list_tools 再 mcp_call_tool。",
        roles=["sound_designer"],
        engines=["web"],
        activation="on_demand",
        capabilities=[SkillCapability(id=mcp_tool_cap, required=False, fallback="退回 WebAudio")],
    ))
    team_profile = svc.library.save("teams", TeamInput(
        name="Suno 制作组",
        description="融合外部 MCP",
        engine="web",
        instructions="合理使用外部音频。",
        members=[{"role": r, "instructions": ""} for r in ("producer", "sound_designer", "web_engineer", "playtester", "qa")],
        skill_ids=[],
        capabilities=[mcp_tool_cap],
    ))

    # Production routes block MCP capabilities where MCP tools are forbidden
    assert route_task_error("html", {"role": "sound_designer", "requires_capabilities": [mcp_tool_cap]})
    assert route_task_error("blender", {"role": "sound_designer", "requires_capabilities": [mcp_tool_cap]})

    project = svc.storage.create_project("MCP 项目", "web", "2d")

    async def check_runtime(shared_mcps: bool):
        ws = svc.workspaces.get(project["id"])
        svc.workspaces.update(project["id"], WorkspaceUpdate(
            expected_version=ws["version"], shared_skills=True, shared_memory=False,
            shared_knowledge=False, shared_mcps=shared_mcps,
        ))
        team = Team(svc)
        run = team.start(project["id"], "生成主题背景音乐", mode="team", team_id=team_profile["id"])
        try:
            assert run["context"]["capabilities"][f"mcp:{server['id']}"] is shared_mcps
            producer_sys = team._system(svc.roles["producer"], project, run)
            ctx = team._ctx(run, "audio_task", "sound_designer")
            loaded = await use_skill(ctx, UseSkillArgs(skill_id=mcp_skill["id"]))
            if shared_mcps:
                assert "已配置且本项目可用" in producer_sys
                assert f'mcp_call_tool(server_id="{server["id"]}", name="compose_bgm")' in loaded
            else:
                assert "当前项目工作空间未开启共享 MCP" in producer_sys
                assert "项目未共享 MCP" in loaded
                assert "退回 WebAudio" in loaded
        finally:
            await team.cancel(run["id"])

    asyncio.run(check_runtime(False))
    asyncio.run(check_runtime(True))

    # Development trial keeps workspace isolated (shared_mcps=False) and reports warning
    dev = svc.development
    draft = dev.create(DraftCreate(kind="skill", artifact={
        "name": "MCP 试运行技能",
        "description": "测试 MCP 提示",
        "instructions": "调用 MCP 工具。",
        "roles": ["sound_designer"],
        "engines": ["web"],
        "enabled": True,
        "activation": "on_demand",
        "capabilities": [{"id": mcp_tool_cap, "required": False, "fallback": "改用 WebAudio"}],
    }))

    async def run_trial():
        team = Team(svc)
        try:
            assert dev.trial_capabilities(draft["id"], "web", False)[0].reason == "workspace"
            trial_doc = dev.trial(draft["id"], DraftTrial(
                expected_version=draft["version"], prompt="测试 MCP 能力", engine="web", request_id="mcp-trial-1",
            ), team)
            trial = trial_doc["trials"][0]
            assert any("默认隔离共享 MCP" in msg for msg in trial.get("capability_warnings", []))
            trial_ws = svc.workspaces.get(trial["project_id"])
            assert trial_ws["policy"]["shared_mcps"] is False
            assert dev.trial_capabilities(draft["id"], "web", True)[0].status == "ready"
            shared = dev.trial(draft["id"], DraftTrial(expected_version=trial_doc["version"], prompt="测试共享 MCP",
                               engine="web", request_id="mcp-trial-2", shared_mcps=True), team)["trials"][0]
            assert svc.workspaces.get(shared["project_id"])["policy"]["shared_mcps"] is True
            assert team.get(shared["run_id"])["context"]["capability_checks"][0]["status"] == "ready"
        finally:
            await team.shutdown()

    asyncio.run(run_trial())


def test_skill_market_import_restores_valid_capabilities_and_rejects_invalid():
    from pathlib import PurePosixPath
    from ruojing.skill_market import _import_skill

    pkg = export_skill_package(SkillHubExport(
        slug="artist-and-mcp",
        author="测试作者",
        version="1.0.0",
        skill=SkillInput(
            name="生图与 MCP 融合方法",
            description="导出再导入保留能力声明",
            instructions="优先用 generate_image，再按需用 MCP。",
            roles=["artist"],
            engines=["web"],
            capabilities=[
                SkillCapability(id="image", required=True, fallback="改用 CC0 素材"),
                SkillCapability(id="mcp:suno-api/compose_bgm", required=False, fallback="WebAudio"),
            ],
        ),
    ))
    with zipfile.ZipFile(io.BytesIO(pkg)) as archive:
        files = {PurePosixPath(info.filename): info for info in archive.infolist()}
        imported = _import_skill(archive, files, PurePosixPath("artist-and-mcp/SKILL.md"))
    assert imported["skill"]["enabled"] is False
    assert imported["skill"]["capabilities"] == [
        {"id": "image", "required": True, "fallback": "改用 CC0 素材"},
        {"id": "mcp:suno-api/compose_bgm", "required": False, "fallback": "WebAudio"},
    ]

    # Malicious or malformed ruojing-capabilities must be rejected
    bad_buf = io.BytesIO()
    with zipfile.ZipFile(bad_buf, "w") as archive:
        archive.writestr(
            "bad-cap/SKILL.md",
            '---\nname: "bad"\ndescription: "bad"\nmetadata:\n  ruojing-capabilities: \'[{"id": "mcp:../escape"}]\'\n---\n\n正文\n',
        )
    with zipfile.ZipFile(io.BytesIO(bad_buf.getvalue())) as archive:
        files = {PurePosixPath(info.filename): info for info in archive.infolist()}
        with pytest.raises(ValueError, match="ruojing-capabilities"):
            _import_skill(archive, files, PurePosixPath("bad-cap/SKILL.md"))

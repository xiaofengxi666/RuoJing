"""Project-local groups of on-demand game methods."""

from typing import NamedTuple


class Preset(NamedTuple):
    group: str
    title: str
    skills: tuple[str, ...]


PRESETS = {
    "tower-defense": Preset("玩法", "塔防技能组合", (
        "gamedev-tower-defense", "craft-economy-pacing", "craft-first-room", "craft-tower-defense-waves")),
    "anime-game": Preset("玩法", "二游技能组合", (
        "craft-anime-stylized-art", "craft-keyframe-readability", "craft-event-vfx", "craft-first-room")),
    "action-combat": Preset("玩法", "动作战斗技能组合", (
        "gamedev-game-feel", "craft-action-combat", "craft-event-vfx", "craft-event-mix")),
    "platformer": Preset("玩法", "平台跳跃技能组合", (
        "gamedev-platformer", "craft-jump-feel", "craft-first-room", "craft-event-mix")),
    "puzzle": Preset("玩法", "益智解谜技能组合", (
        "gamedev-puzzle", "craft-puzzle-clues", "craft-hud-input-flow", "craft-regression-route")),
    "card-roguelike": Preset("玩法", "卡牌肉鸽技能组合", (
        "gamedev-card-game", "gamedev-roguelike", "craft-economy-pacing", "craft-hud-input-flow")),
    "rpg-narrative": Preset("玩法", "RPG 与叙事技能组合", (
        "gamedev-rpg", "gamedev-dialogue-systems", "craft-choice-payoff", "craft-first-room")),
    "visual-novel": Preset("玩法", "视觉小说技能组合", (
        "gamedev-visual-novel", "gamedev-dialogue-systems", "craft-choice-payoff", "craft-hud-input-flow")),
    "fps-shooter": Preset("玩法", "第一人称射击技能组合", (
        "gamedev-fps-shooter", "gamedev-camera-systems", "craft-event-vfx", "craft-frame-budget")),
    "survival-crafting": Preset("玩法", "生存建造技能组合", (
        "gamedev-survival-crafting", "craft-economy-pacing", "craft-first-room", "craft-hud-input-flow")),
    "game-ai": Preset("专项", "角色 AI 与行为决策", (
        "gamedev-game-ai", "gamedev-ai-behavior-trees-utility-ai", "craft-regression-route")),
    "level-generation": Preset("专项", "关卡设计与程序生成", (
        "gamedev-level-design", "gamedev-procedural-gen", "craft-first-room", "craft-puzzle-clues")),
    "controls": Preset("专项", "操作、物理与镜头", (
        "gamedev-input-systems", "gamedev-physics-tuning", "gamedev-camera-systems", "gamedev-game-feel")),
    "interface": Preset("专项", "界面交互与输入恢复", (
        "gamedev-game-ui-ux", "gamedev-input-systems", "craft-hud-input-flow", "craft-regression-route")),
    "progression": Preset("专项", "数值成长与存档", (
        "craft-economy-pacing", "gamedev-save-systems", "craft-regression-route")),
    "art-assets": Preset("专项", "原画、模型与镜头验收", (
        "gamedev-create-game-assets", "craft-low-poly-prop", "craft-keyframe-readability")),
    "effects-audio": Preset("专项", "特效、音频与事件同步", (
        "gamedev-shader-programming", "craft-event-vfx", "gamedev-audio-design", "craft-event-mix")),
    "performance": Preset("专项", "性能分析与回归", (
        "gamedev-performance-optimization", "craft-frame-budget", "craft-regression-route")),
    "player-research": Preset("体验打磨", "趣味性与首局观察", (
        "craft-fun-diagnosis", "craft-first-minute", "studio-playtest-report")),
    "art-direction": Preset("体验打磨", "美术统筹与视觉演出", (
        "craft-style-audit", "craft-visual-staging", "craft-keyframe-readability")),
    "game-polish": Preset("体验打磨", "难度平衡与成品打磨", (
        "craft-adaptive-balance", "craft-finish-pass", "craft-regression-route")),
    "wechat-mini-game": Preset("小游戏", "微信小游戏技能组合", (
        "craft-wechat-mini-game", "craft-short-video-mini-game-analysis", "craft-hud-input-flow", "craft-frame-budget")),
    "douyin-mini-game": Preset("小游戏", "抖音小游戏技能组合", (
        "craft-douyin-mini-game", "craft-short-video-mini-game-analysis", "craft-hud-input-flow", "craft-frame-budget")),
    "kuaishou-mini-game": Preset("小游戏", "快手小游戏技能组合", (
        "craft-kuaishou-mini-game", "craft-short-video-mini-game-analysis", "craft-hud-input-flow", "craft-frame-budget")),
    "web-threejs": Preset("引擎", "three.js 场景与模型", (
        "gamedev-threejs-scene-setup", "gamedev-threejs-gltf-loading", "gamedev-threejs-materials-lighting",
        "craft-web-3d-production")),
    "web-phaser": Preset("引擎", "Phaser 场景与物理适配", (
        "gamedev-phaser-core", "gamedev-phaser-arcade-physics", "gamedev-physics-tuning")),
    "web-pixijs": Preset("引擎", "PixiJS 渲染与资源适配", (
        "gamedev-pixijs-rendering", "gamedev-create-game-assets", "craft-frame-budget")),
    "godot-core": Preset("引擎", "Godot 工程与数据组织", (
        "gamedev-godot-gdscript", "gamedev-godot-nodes-scenes", "gamedev-godot-signals-groups", "gamedev-godot-resources")),
    "godot-2d": Preset("引擎", "Godot 2D 场景与操控", (
        "gamedev-godot-2d-movement", "gamedev-godot-tilemap", "gamedev-godot-physics", "gamedev-godot-animation")),
    "godot-3d": Preset("引擎", "Godot 3D 场景与表现", (
        "gamedev-godot-3d-essentials", "gamedev-godot-shaders", "gamedev-godot-animation", "gamedev-godot-physics")),
    "godot-presentation": Preset("引擎", "Godot 界面与声画反馈", (
        "gamedev-godot-ui-control", "gamedev-godot-audio", "gamedev-godot-signals-groups", "craft-event-mix")),
    "godot-delivery": Preset("引擎", "Godot 联机、回归与导出", (
        "gamedev-godot-multiplayer", "gamedev-godot-gdscript-headless-testing", "gamedev-godot-export")),
    "unity-core": Preset("引擎", "Unity 脚本、数据与构建", (
        "gamedev-unity-csharp-scripting", "gamedev-unity-scriptableobjects", "gamedev-unity-build-pipeline")),
    "unity-gameplay": Preset("引擎", "Unity 角色与场景交互", (
        "gamedev-unity-input-system", "gamedev-unity-animation", "gamedev-unity-physics", "gamedev-unity-navmesh",
        "gamedev-unity-tilemap-2d")),
    "unreal-core": Preset("引擎", "Unreal 玩法、输入与打包", (
        "gamedev-unreal-cpp-gameplay", "gamedev-unreal-enhanced-input", "gamedev-unreal-packaging")),
    "unreal-integration": Preset("引擎", "Unreal 蓝图迁移与表现", (
        "gamedev-unreal-blueprints", "gamedev-unreal-behavior-trees", "gamedev-unreal-niagara")),
    "bevy-transfer": Preset("移植", "Bevy ECS 移植到 AOT", (
        "gamedev-bevy-ecs", "gamedev-input-systems", "craft-regression-route")),
    "godot-csharp-transfer": Preset("移植", "Godot C# 玩法迁移与复验", (
        "gamedev-godot-csharp", "gamedev-godot-gdscript", "gamedev-godot-gdscript-headless-testing")),
    "love2d-transfer": Preset("移植", "LÖVE 游戏循环迁移", (
        "gamedev-love2d-core", "gamedev-input-systems", "craft-regression-route")),
    "pygame-transfer": Preset("移植", "pygame 精灵与碰撞迁移", (
        "gamedev-pygame-core", "gamedev-physics-tuning", "craft-regression-route")),
    "roblox-transfer": Preset("移植", "Roblox 工程与玩法迁移", (
        "gamedev-roblox-studio-workflow", "gamedev-roblox-luau", "gamedev-roblox-characters",
        "gamedev-roblox-ui", "gamedev-roblox-datastores")),
    "roblox-multiplayer": Preset("移植", "Roblox 联机与物理迁移", (
        "gamedev-roblox-networking", "gamedev-roblox-physics", "gamedev-godot-multiplayer")),
    "studio-production": Preset("流程", "工作室立项与验收组合", (
        "studio-production-brief", "studio-genre-card", "studio-playtest-report", "studio-release-checklist")),
    "studio-prototype": Preset("流程", "快速原型与核心循环", (
        "gamedev-router", "gamedev-game-jam", "gamedev-prototype-fast", "craft-core-loop-probe")),
    "studio-iteration": Preset("流程", "任务交接与试玩迭代", (
        "studio-story-readiness", "studio-scope-check", "studio-vertical-slice", "studio-change-after-play")),
    "itch-delivery": Preset("流程", "itch.io 发布交接", (
        "gamedev-itch-publish", "studio-release-checklist")),
    "steam-delivery": Preset("流程", "Steam 发布交接", (
        "gamedev-steam-publish", "studio-release-checklist")),
}

SKILL_PRESETS = {identity: preset.skills for identity, preset in PRESETS.items()}

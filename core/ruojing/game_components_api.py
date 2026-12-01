"""Reusable game component catalog and project installation endpoints."""
from pathlib import PurePosixPath
import re
from textwrap import dedent
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .storage import FileConflictError, PathError

router = APIRouter(prefix="/api", tags=["game-components"])

ENGINE_IDS = {"web", "godot", "unity", "unreal", "cocos", "dsl", "wechat", "android", "aot"}
COMPONENT_ID = r"^[a-z][a-z0-9-]{1,47}$"
COMPONENT_VERSION = r"^\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.-]+)?$"
TEXT_COMPONENT_SUFFIXES = {".js", ".mjs", ".ts", ".gd", ".cs", ".json", ".css", ".html", ".md", ".txt", ".shader", ".gdshader"}


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ComponentFile(StrictModel):
    path: str = Field(min_length=1, max_length=180)
    content: str = Field(min_length=1, max_length=160_000)

    @field_validator("path")
    @classmethod
    def safe_relative_path(cls, value):
        path = PurePosixPath(value)
        windows_reserved = re.compile(r"(?i)^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?$")
        if ("\\" in value or ":" in value or path.is_absolute() or
                any(part in {"", ".", ".."} for part in path.parts) or
                any(part != part.strip(" .") or re.search(r'[<>"|?*\x00-\x1f]', part) or windows_reserved.fullmatch(part)
                    for part in path.parts) or
                path.as_posix() != value or
                value.lower() in {"component.json", "manifest.json"} or
                path.suffix.lower() not in TEXT_COMPONENT_SUFFIXES):
            raise ValueError("组件文件须为安全的相对文本路径，且不能覆盖清单文件")
        return value


class GameComponent(StrictModel):
    id: str = Field(pattern=COMPONENT_ID)
    name: str = Field(min_length=1, max_length=80)
    version: str = Field(pattern=COMPONENT_VERSION)
    engines: list[str] = Field(min_length=1, max_length=9)
    category: Literal["ui", "gameplay", "combat", "progression", "effects", "system"]
    license: str = Field(default="UNLICENSED", max_length=80)
    description: str = Field(min_length=1, max_length=400)
    tags: list[str] = Field(default_factory=list, max_length=12)
    features: list[str] = Field(default_factory=list, max_length=16)
    dependencies: list[str] = Field(default_factory=list, max_length=12)
    interfaces: list[str] = Field(default_factory=list, max_length=16)
    canvas_summary: str = Field(default="", max_length=1200)
    agent_instructions: str = Field(min_length=1, max_length=6000)
    files: list[ComponentFile] = Field(min_length=1, max_length=24)

    @field_validator("engines")
    @classmethod
    def valid_engines(cls, value):
        if any(engine not in ENGINE_IDS and engine != "*" for engine in value):
            raise ValueError("包含不支持的游戏引擎标识")
        if len(set(value)) != len(value):
            raise ValueError("游戏引擎标识不能重复")
        return value

    @model_validator(mode="after")
    def bounded_files(self):
        paths = [item.path.casefold() for item in self.files]
        if len(set(paths)) != len(paths):
            raise ValueError("组件文件路径不能重复")
        if self.id in self.dependencies or len(set(self.dependencies)) != len(self.dependencies):
            raise ValueError("组件依赖不能重复或引用自身")
        if sum(len(item.content.encode("utf-8")) for item in self.files) > 500_000:
            raise ValueError("组件源码总大小不能超过 500 KB")
        return self


class InstallGameComponent(StrictModel):
    component: GameComponent
    effect_asset_ids: list[str] = Field(default_factory=list, max_length=32)


def _rpg_lobby_component() -> GameComponent:
    return GameComponent(
        id="rpg-lobby-ui", name="二次元 RPG 主界面", version="1.0.0", engines=["web"], license="Apache-2.0",
        category="ui", description="带角色展示、资源栏、功能入口与出击按钮的响应式游戏大厅。",
        tags=["二次元", "主界面", "RPG"],
        features=["响应式角色展示区", "资源与体力栏", "功能入口导航", "角色队伍栏", "出击操作"],
        interfaces=["mountRpgLobby(root, options)", "options.characterImage/backgroundImage 为可选资源 URL", "通过 onNavigate(key) 与 onStart() 回调接入游戏"],
        canvas_summary="二次元 RPG 大厅界面，含角色展示、资源栏、功能导航和出击入口。",
        agent_instructions=(
            "将此组件接入游戏的主菜单场景。先阅读组件源码与现有路由，复用当前项目的角色、资源和导航数据。"
            "在主菜单根元素调用 mountRpgLobby(root, options)，传入角色立绘和背景资源 URL，并连接 onNavigate 与 onStart。"
            "保留项目现有存档和玩法入口，不要创建第二套角色数据。确认桌面与窄屏布局、按钮可操作、资源缺失时有合理占位。"
        ),
        files=[
            ComponentFile(path="rpg-lobby.js", content=dedent("""\
                const NAV_ITEMS = [
                  ["characters", "角色"], ["formation", "编队"], ["missions", "任务"], ["recruit", "招募"],
                ];

                function actionButton(label, key, onClick, className = "") {
                  const button = document.createElement("button");
                  button.type = "button";
                  button.className = className;
                  button.textContent = label;
                  button.addEventListener("click", () => onClick?.(key));
                  return button;
                }

                export function mountRpgLobby(root, options = {}) {
                  if (!(root instanceof HTMLElement)) throw new TypeError("A lobby root element is required");
                  const shell = document.createElement("main");
                  shell.className = "rpg-lobby";

                  const top = document.createElement("header");
                  top.className = "rpg-lobby__top";
                  const brand = document.createElement("strong");
                  brand.textContent = options.title || "星界物语";
                  top.append(brand);
                  const resources = document.createElement("div");
                  resources.className = "rpg-lobby__resources";
                  for (const [label, value] of Object.entries(options.resources || { "体力": 89, "星晶": 15064, "金币": 5006 })) {
                    const item = document.createElement("span");
                    item.textContent = `${label}  ${value}`;
                    resources.append(item);
                  }
                  top.append(resources);

                  const stage = document.createElement("section");
                  stage.className = "rpg-lobby__stage";
                  if (options.backgroundImage) stage.style.setProperty("--rpg-lobby-background", `url("${options.backgroundImage}")`);
                  const character = document.createElement("img");
                  character.className = "rpg-lobby__character";
                  character.alt = options.characterName || "当前出战角色";
                  if (options.characterImage) character.src = options.characterImage;
                  const copy = document.createElement("div");
                  copy.className = "rpg-lobby__character-copy";
                  const name = document.createElement("h1");
                  name.textContent = options.characterName || "星野";
                  const subtitle = document.createElement("p");
                  subtitle.textContent = options.subtitle || "春日花海 · 角色展示";
                  copy.append(name, subtitle);
                  stage.append(character, copy);

                  const navigation = document.createElement("nav");
                  navigation.className = "rpg-lobby__nav";
                  navigation.setAttribute("aria-label", "游戏功能");
                  for (const [key, label] of NAV_ITEMS) navigation.append(actionButton(label, key, options.onNavigate));

                  const footer = document.createElement("footer");
                  footer.className = "rpg-lobby__footer";
                  const team = document.createElement("div");
                  team.className = "rpg-lobby__team";
                  for (const member of options.team || ["队员一", "队员二", "队员三"]) {
                    const portrait = document.createElement("span");
                    portrait.textContent = member;
                    team.append(portrait);
                  }
                  const start = actionButton(options.startLabel || "出发", "start", options.onStart, "rpg-lobby__start");
                  footer.append(team, start);
                  shell.append(top, stage, navigation, footer);
                  root.replaceChildren(shell);
                  return () => root.replaceChildren();
                }
                """)),
            ComponentFile(path="rpg-lobby.css", content=dedent("""\
                .rpg-lobby {
                  --rpg-lobby-ink: #272744;
                  --rpg-lobby-pink: #ef78aa;
                  --rpg-lobby-lilac: #9d8be7;
                  --rpg-lobby-cyan: #83d6e7;
                  position: relative;
                  display: grid;
                  grid-template-rows: auto minmax(280px, 1fr) auto auto;
                  min-height: min(760px, 100vh);
                  overflow: hidden;
                  color: var(--rpg-lobby-ink);
                  background: linear-gradient(145deg, #e9f7ff, #fcecf6 55%, #fff4d9);
                  font-family: Inter, "Noto Sans SC", sans-serif;
                }
                .rpg-lobby__top, .rpg-lobby__footer, .rpg-lobby__nav {
                  display: flex;
                  align-items: center;
                  justify-content: space-between;
                  gap: 12px;
                  padding: 14px 20px;
                }
                .rpg-lobby__top { background: #fff9; border-bottom: 1px solid #fff; }
                .rpg-lobby__resources, .rpg-lobby__team { display: flex; flex-wrap: wrap; gap: 8px; }
                .rpg-lobby__resources span, .rpg-lobby__team span {
                  padding: 7px 11px;
                  border: 1px solid #fff;
                  border-radius: 6px;
                  background: #fff9;
                  font-size: 13px;
                }
                .rpg-lobby__stage {
                  position: relative;
                  display: grid;
                  min-height: 340px;
                  overflow: hidden;
                  place-items: center;
                  background-image: linear-gradient(90deg, #fff5 0%, transparent 60%), var(--rpg-lobby-background, radial-gradient(ellipse at 55% 78%, #fff 0 10%, #f8cde0 10% 25%, #bde9f0 58%, #9795db 100%));
                  background-position: center;
                  background-size: cover;
                }
                .rpg-lobby__character { position: absolute; bottom: 0; left: 50%; width: min(48%, 430px); max-height: 90%; object-fit: contain; transform: translateX(-50%); }
                .rpg-lobby__character-copy { position: absolute; bottom: 22px; left: 22px; z-index: 1; max-width: 55%; padding: 12px 16px; border-radius: 6px; background: #fffC; }
                .rpg-lobby__character-copy h1 { margin: 0; font-size: 24px; }
                .rpg-lobby__character-copy p { margin: 5px 0 0; font-size: 13px; }
                .rpg-lobby__nav { justify-content: center; flex-wrap: wrap; background: #fff9; }
                .rpg-lobby button { min-height: 42px; padding: 8px 15px; border: 1px solid #fff; border-radius: 6px; color: inherit; background: #fffD; font: inherit; cursor: pointer; }
                .rpg-lobby button:hover { border-color: var(--rpg-lobby-lilac); background: #fff; }
                .rpg-lobby .rpg-lobby__start { min-width: 120px; border-color: var(--rpg-lobby-pink); color: #fff; background: var(--rpg-lobby-pink); font-weight: 700; }
                @media (max-width: 640px) {
                  .rpg-lobby { grid-template-rows: auto minmax(300px, 1fr) auto auto; }
                  .rpg-lobby__top, .rpg-lobby__footer { align-items: flex-start; flex-direction: column; padding: 12px; }
                  .rpg-lobby__stage { min-height: 300px; }
                  .rpg-lobby__character { width: 78%; }
                  .rpg-lobby__character-copy { bottom: 12px; left: 12px; }
                  .rpg-lobby__nav { justify-content: flex-start; padding: 10px 12px; }
                }
                """)),
        ],
    )


def _mini_game_lobby_component() -> GameComponent:
    return GameComponent(
        id="mini-game-lobby", name="通用小游戏大厅", version="1.0.0", engines=["web"], license="Apache-2.0",
        category="ui", description="竖屏优先的休闲小游戏开始界面，含标题、最高分、模式选择、开始按钮和可配置的次级入口。",
        tags=["大厅", "开始界面", "休闲", "小游戏"],
        features=["竖屏优先并适配横屏短屏", "刘海与底部安全区留白", "可选模式/关卡选择与未解锁状态",
                  "最高分展示", "音效开关", "排行、设置等次级入口可配置或关闭", "update() 局部刷新时保留键盘焦点"],
        interfaces=["mountMiniGameLobby(root, options) 返回 { update(partial), selectedMode, destroy() }",
                    "options.title/subtitle/logoImage/backgroundImage/bestScore/bestScoreLabel/startLabel/footerText",
                    "options.modes: [{ key, label, description?, locked? }]，options.selectedMode 指定默认模式",
                    "options.actions: [{ key, label }]，传 false 隐藏全部次级入口",
                    "回调 onStart(modeKey)、onSelectMode(modeKey)、onAction(key)、onToggleSound(enabled)；提供 onToggleSound 才显示音效开关",
                    "options.autofocus 为 true 时挂载后聚焦开始按钮"],
        canvas_summary="通用小游戏大厅，含标题、最高分、模式选择、开始游戏和排行/设置等入口。",
        agent_instructions=(
            "将此组件作为游戏的开始界面，挂在独立于游戏画布的 DOM 根元素上，开始游戏时隐藏或 destroy() 大厅再启动玩法循环。"
            "先阅读项目现有的存档、关卡与音频开关，把最高分、已解锁模式和音效状态从存档传入，不要另建一套数据；"
            "游戏结束返回大厅时用 update({ bestScore }) 刷新而不是重新挂载。"
            "只保留游戏真正实现的入口：没有排行榜就传 actions: false 或删掉该项，不要放点了没反应的按钮。"
            "onAction 里打开的弹窗关闭后把焦点还给触发按钮。"
            "该组件依赖 DOM，只适用于网页或 H5 版本；微信小游戏原生环境没有 DOM，需要在画布内另行实现同样的流程。"
            "验收时检查 375×667 竖屏、667×375 横屏和桌面宽屏，确认开始按钮不被安全区或底部手势条遮挡、未解锁模式不能开始。"
        ),
        files=[
            ComponentFile(path="mini-game-lobby.js", content=dedent("""\
                const DEFAULT_ACTIONS = [
                  { key: "leaderboard", label: "排行榜" },
                  { key: "settings", label: "设置" },
                ];

                function cssUrl(value) {
                  return `url("${String(value).replace(/["\\\\\\n\\r]/g, encodeURIComponent)}")`;
                }

                function button(label, className, focusKey) {
                  const element = document.createElement("button");
                  element.type = "button";
                  element.className = className;
                  element.dataset.focusKey = focusKey;
                  if (label) element.textContent = label;
                  return element;
                }

                function textElement(tag, className, text) {
                  const element = document.createElement(tag);
                  element.className = className;
                  element.textContent = text;
                  return element;
                }

                export function mountMiniGameLobby(root, options = {}) {
                  if (!(root instanceof HTMLElement)) throw new TypeError("A lobby root element is required");
                  let state = { ...options };
                  let selectedMode = state.selectedMode ?? null;
                  const shell = document.createElement("main");
                  shell.className = "mini-lobby";
                  root.replaceChildren(shell);

                  function modes() {
                    return Array.isArray(state.modes) ? state.modes.filter(mode => mode && mode.key) : [];
                  }

                  function resolveMode() {
                    const list = modes();
                    return list.find(mode => mode.key === selectedMode && !mode.locked) || list.find(mode => !mode.locked) || null;
                  }

                  function findFocusTarget(key) {
                    return [...shell.querySelectorAll("button")].find(item => item.dataset.focusKey === key && !item.disabled);
                  }

                  function render() {
                    const active = document.activeElement;
                    const focusedKey = active instanceof HTMLElement && shell.contains(active) ? active.dataset.focusKey : null;
                    const list = modes();
                    const mode = resolveMode();
                    selectedMode = mode ? mode.key : null;

                    if (state.backgroundImage) shell.style.setProperty("--mini-lobby-background", cssUrl(state.backgroundImage));
                    else shell.style.removeProperty("--mini-lobby-background");

                    const top = document.createElement("header");
                    top.className = "mini-lobby__top";
                    if (typeof state.onToggleSound === "function") {
                      const enabled = state.soundEnabled !== false;
                      const sound = button(enabled ? "音效 开" : "音效 关", "mini-lobby__chip", "sound");
                      sound.setAttribute("aria-pressed", String(enabled));
                      sound.addEventListener("click", () => {
                        state = { ...state, soundEnabled: !enabled };
                        render();
                        state.onToggleSound(!enabled);
                      });
                      top.append(sound);
                    }

                    const hero = document.createElement("section");
                    hero.className = "mini-lobby__hero";
                    if (state.logoImage) {
                      const logo = document.createElement("img");
                      logo.className = "mini-lobby__logo";
                      logo.src = state.logoImage;
                      logo.alt = "";
                      hero.append(logo);
                    }
                    hero.append(textElement("h1", "mini-lobby__title", state.title || "小游戏"));
                    if (state.subtitle) hero.append(textElement("p", "mini-lobby__subtitle", state.subtitle));
                    if (state.bestScore !== undefined && state.bestScore !== null) {
                      hero.append(textElement("p", "mini-lobby__best", `${state.bestScoreLabel || "最高分"}  ${state.bestScore}`));
                    }

                    const parts = [top, hero];
                    if (list.length) {
                      const group = document.createElement("div");
                      group.className = "mini-lobby__modes";
                      group.setAttribute("role", "group");
                      group.setAttribute("aria-label", "选择模式");
                      for (const item of list) {
                        const option = button("", "mini-lobby__mode", `mode:${item.key}`);
                        option.append(textElement("span", "mini-lobby__mode-label", item.label || item.key));
                        const detail = item.locked ? "未解锁" : item.description;
                        if (detail) option.append(textElement("span", "mini-lobby__mode-detail", detail));
                        option.disabled = Boolean(item.locked);
                        option.setAttribute("aria-pressed", String(item.key === selectedMode));
                        option.addEventListener("click", () => {
                          selectedMode = item.key;
                          render();
                          state.onSelectMode?.(item.key);
                        });
                        group.append(option);
                      }
                      parts.push(group);
                    }

                    const start = button(state.startLabel || "开始游戏", "mini-lobby__start", "start");
                    start.disabled = list.length > 0 && !mode;
                    start.addEventListener("click", () => state.onStart?.(selectedMode));
                    parts.push(start);

                    const actions = state.actions === false ? [] : (Array.isArray(state.actions) ? state.actions : DEFAULT_ACTIONS);
                    if (actions.length) {
                      const nav = document.createElement("nav");
                      nav.className = "mini-lobby__actions";
                      nav.setAttribute("aria-label", "更多功能");
                      for (const action of actions.filter(item => item && item.key)) {
                        const entry = button(action.label || action.key, "mini-lobby__chip", `action:${action.key}`);
                        entry.addEventListener("click", () => state.onAction?.(action.key));
                        nav.append(entry);
                      }
                      parts.push(nav);
                    }
                    if (state.footerText) parts.push(textElement("p", "mini-lobby__footer", state.footerText));

                    shell.replaceChildren(...parts);
                    if (focusedKey) (findFocusTarget(focusedKey) || findFocusTarget("start"))?.focus({ preventScroll: true });
                  }

                  render();
                  if (state.autofocus === true) findFocusTarget("start")?.focus({ preventScroll: true });

                  return {
                    update(next = {}) {
                      state = { ...state, ...next };
                      if ("selectedMode" in next) selectedMode = next.selectedMode;
                      render();
                    },
                    get selectedMode() { return selectedMode; },
                    destroy() { root.replaceChildren(); },
                  };
                }
                """)),
            ComponentFile(path="mini-game-lobby.css", content=dedent("""\
                .mini-lobby {
                  --mini-lobby-ink: #1f2a37;
                  --mini-lobby-accent: #ff7a45;
                  --mini-lobby-accent-ink: #fff;
                  --mini-lobby-surface: rgb(255 255 255 / 78%);
                  box-sizing: border-box;
                  display: flex;
                  flex-direction: column;
                  align-items: center;
                  gap: 16px;
                  min-height: 100vh;
                  min-height: 100dvh;
                  padding: max(12px, env(safe-area-inset-top)) max(16px, env(safe-area-inset-right))
                    max(20px, env(safe-area-inset-bottom)) max(16px, env(safe-area-inset-left));
                  color: var(--mini-lobby-ink);
                  background: var(--mini-lobby-background, linear-gradient(180deg, #bfe8ff 0%, #fff3d6 100%)) center / cover no-repeat;
                  font-family: system-ui, "PingFang SC", "Noto Sans SC", sans-serif;
                  text-align: center;
                }
                .mini-lobby *, .mini-lobby *::before, .mini-lobby *::after { box-sizing: inherit; }
                .mini-lobby__top { display: flex; justify-content: flex-end; width: 100%; max-width: 480px; min-height: 44px; }
                .mini-lobby__hero { display: grid; justify-items: center; gap: 8px; margin-top: auto; width: 100%; max-width: 480px; }
                .mini-lobby__logo { width: min(60vw, 240px); max-height: 30vh; object-fit: contain; }
                .mini-lobby__title { margin: 0; font-size: clamp(30px, 9vw, 48px); line-height: 1.1; overflow-wrap: anywhere; }
                .mini-lobby__subtitle { margin: 0; font-size: 15px; opacity: .8; }
                .mini-lobby__best { margin: 4px 0 0; padding: 6px 14px; border-radius: 999px; background: var(--mini-lobby-surface); font-weight: 700; }
                .mini-lobby__modes { display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 10px; width: 100%; max-width: 480px; }
                .mini-lobby button {
                  min-height: 44px;
                  border: 2px solid transparent;
                  border-radius: 12px;
                  color: inherit;
                  background: var(--mini-lobby-surface);
                  font: inherit;
                  cursor: pointer;
                  touch-action: manipulation;
                }
                .mini-lobby button:focus-visible { outline: 3px solid var(--mini-lobby-ink); outline-offset: 2px; }
                .mini-lobby button:disabled { cursor: not-allowed; opacity: .55; }
                .mini-lobby__mode { display: grid; gap: 2px; padding: 10px 12px; }
                .mini-lobby__mode[aria-pressed="true"] { border-color: var(--mini-lobby-accent); background: #fff; }
                .mini-lobby__mode[aria-pressed="true"] .mini-lobby__mode-label::before { content: "✓ "; }
                .mini-lobby__mode:disabled { border-style: dashed; border-color: currentColor; }
                .mini-lobby__mode-label { font-weight: 700; }
                .mini-lobby__mode-detail { font-size: 12px; opacity: .75; }
                .mini-lobby .mini-lobby__start {
                  width: min(100%, 320px);
                  min-height: 56px;
                  margin-top: 4px;
                  color: var(--mini-lobby-accent-ink);
                  background: var(--mini-lobby-accent);
                  font-size: 20px;
                  font-weight: 800;
                  box-shadow: 0 6px 0 rgb(0 0 0 / 18%);
                }
                .mini-lobby .mini-lobby__start:not(:disabled):active { transform: translateY(3px); box-shadow: 0 3px 0 rgb(0 0 0 / 18%); }
                .mini-lobby__actions { display: flex; flex-wrap: wrap; justify-content: center; gap: 10px; margin-bottom: auto; }
                .mini-lobby__chip { padding: 8px 16px; }
                .mini-lobby__footer { margin: 0; font-size: 12px; opacity: .7; }
                @media (orientation: landscape) and (max-height: 500px) {
                  .mini-lobby { display: grid; grid-template-columns: 1fr 1fr; grid-template-rows: auto 1fr auto auto; align-items: center; column-gap: 24px; row-gap: 10px; }
                  .mini-lobby__top { grid-column: 1 / -1; max-width: none; }
                  .mini-lobby__hero { grid-column: 1; grid-row: 2 / 5; margin: 0; }
                  .mini-lobby__logo { max-height: 40vh; }
                  .mini-lobby__modes, .mini-lobby__start, .mini-lobby__actions, .mini-lobby__footer { grid-column: 2; justify-self: center; margin: 0; }
                }
                @media (prefers-reduced-motion: reduce) {
                  .mini-lobby .mini-lobby__start:not(:disabled):active { transform: none; }
                }
                """)),
        ],
    )


def _character_collection_component() -> GameComponent:
    return GameComponent(
        id="character-collection", name="角色收集与养成", version="1.0.0", engines=["web"], license="Apache-2.0",
        category="progression", description="角色档案、稀有度、等级经验和队伍成员的轻量数据层。",
        tags=["角色", "卡牌", "养成"],
        features=["角色 ID 去重", "经验与等级成长", "稀有度和属性字段", "本地存档友好的 JSON 状态"],
        interfaces=["createCharacterCollection(initialCharacters)", "collection.add(character)", "collection.gainExperience(id, amount)", "collection.list()"],
        canvas_summary="角色收集与成长数据，描述角色属性、等级和解锁状态。",
        agent_instructions=(
            "复用该集合管理角色解锁与经验，不要在 UI 中维护另一份角色列表。将角色对象扩展到现有游戏需要的属性，"
            "并把 collection.list() 的结果接入角色页和编队页。用项目现有存档机制持久化 exportState() 的结果。"
            "验收重复解锁不会产生重复角色，经验增长会正确跨级，旧存档缺省字段可以正常读取。"
        ),
        files=[ComponentFile(path="character-collection.js", content=dedent("""\
            export function createCharacterCollection(initialCharacters = []) {
              const characters = new Map(initialCharacters.map(character => [character.id, { level: 1, experience: 0, ...character }]));
              return {
                add(character) {
                  if (!character?.id) throw new TypeError("A character id is required");
                  if (characters.has(character.id)) return false;
                  characters.set(character.id, { level: 1, experience: 0, ...character });
                  return true;
                },
                gainExperience(id, amount) {
                  const character = characters.get(id);
                  if (!character) throw new Error(`Unknown character: ${id}`);
                  if (!Number.isFinite(amount) || amount < 0) throw new RangeError("Experience must be non-negative");
                  let experience = character.experience + amount;
                  let level = character.level;
                  while (experience >= level * 100) { experience -= level * 100; level += 1; }
                  const next = { ...character, level, experience };
                  characters.set(id, next);
                  return { ...next };
                },
                list() { return [...characters.values()].map(character => ({ ...character })); },
                exportState() { return this.list(); },
              };
            }
            """))],
    )


def _recruitment_component() -> GameComponent:
    return GameComponent(
        id="gacha-recruitment", name="角色招募与保底", version="1.0.0", engines=["web"], license="Apache-2.0",
        category="progression", description="可配置卡池、稀有度权重和保底计数的招募逻辑。",
        dependencies=["character-collection"],
        tags=["招募", "卡池", "抽卡"],
        features=["权重抽取", "可配置保底", "可注入随机数", "结果可由外层存档"],
        interfaces=["createRecruitment({ pool, pityLimit, random })", "recruitment.draw(count)", "recruitment.exportState()"],
        canvas_summary="角色招募卡池与保底规则，描述消耗、概率和保底次数。",
        agent_instructions=(
            "将招募逻辑接到项目货币和角色收集组件。消耗只在确认抽取后扣除，结果写入角色集合，保底状态进入存档。"
            "公开概率与保底规则，并用注入的 random 函数编写确定性验证。不要把真实付费接入此组件。"
        ),
        files=[ComponentFile(path="recruitment.js", content=dedent("""\
            export function createRecruitment({ pool, pityLimit = 90, random = Math.random, state = {} }) {
              if (!Array.isArray(pool) || !pool.length) throw new TypeError("A non-empty pool is required");
              const entries = pool.map(item => ({ ...item, weight: Number(item.weight) }));
              if (entries.some(item => !item.id || !Number.isFinite(item.weight) || item.weight <= 0)) {
                throw new TypeError("Every pool item needs an id and positive weight");
              }
              let drawsSinceRare = Math.max(0, Number(state.drawsSinceRare) || 0);
              function pick() {
                const total = entries.reduce((sum, item) => sum + item.weight, 0);
                let cursor = random() * total;
                return entries.find(item => (cursor -= item.weight) < 0) || entries.at(-1);
              }
              return {
                draw(count = 1) {
                  if (!Number.isInteger(count) || count < 1 || count > 100) throw new RangeError("Draw count must be 1-100");
                  const results = [];
                  for (let index = 0; index < count; index += 1) {
                    const result = drawsSinceRare + 1 >= pityLimit ? entries.find(item => item.rarity === "rare") || pick() : pick();
                    drawsSinceRare = result.rarity === "rare" ? 0 : drawsSinceRare + 1;
                    results.push({ ...result });
                  }
                  return results;
                },
                exportState() { return { drawsSinceRare }; },
              };
            }
            """))],
    )


CATALOG = tuple(_component.model_dump() for _component in (
    _rpg_lobby_component(), _mini_game_lobby_component(), _character_collection_component(), _recruitment_component(),
))


@router.get("/game-components")
def game_component_catalog():
    return [dict(item) for item in CATALOG]


@router.post("/game-components/validate")
def validate_game_component(component: GameComponent):
    return component.model_dump()


@router.get("/projects/{pid}/components")
def project_game_components(request: Request, pid: str):
    try:
        project = request.app.state.services.storage.get_project(pid)
    except KeyError:
        raise HTTPException(404, "项目不存在") from None
    return project.get("game_components", [])


@router.get("/projects/{pid}/components/{component_id}/manifest")
def project_game_component_manifest(request: Request, pid: str, component_id: str):
    storage = request.app.state.services.storage
    try:
        project = storage.get_project(pid)
    except KeyError:
        raise HTTPException(404, "项目不存在") from None
    component = next((item for item in project.get("game_components", []) if item.get("id") == component_id), None)
    if component is None:
        raise HTTPException(404, "项目中没有此组件")
    try:
        raw = storage.read_game_file(pid, component["manifest_path"])
        revision, _ = storage.game_file_digest(pid, component["manifest_path"])
        if component.get("package_sha256") and revision != component["package_sha256"]:
            raise ValueError("component manifest digest changed")
        return GameComponent.model_validate_json(raw).model_dump()
    except (FileNotFoundError, ValueError, PathError):
        raise HTTPException(409, "组件清单文件不存在或已被修改") from None


@router.post("/projects/{pid}/components", status_code=201)
def install_game_component(request: Request, pid: str, body: InstallGameComponent):
    storage = request.app.state.services.storage
    try:
        project = storage.get_project(pid)
    except KeyError:
        raise HTTPException(404, "项目不存在") from None
    component = body.component
    if "*" not in component.engines and project["engine"] not in component.engines:
        raise HTTPException(422, f"组件只支持 {', '.join(component.engines)}，当前项目使用 {project['engine']}")
    assets = {item["id"] for item in storage.list_assets(pid)
              if item.get("kind") == "image" and item.get("meta", {}).get("pixel_effect")}
    missing_assets = sorted(set(body.effect_asset_ids) - assets)
    if missing_assets:
        raise HTTPException(422, "特效关联包含不属于当前项目的资产")
    current = next((item for item in project.get("game_components", []) if item.get("id") == component.id), None)
    installed_ids = {item.get("id") for item in project.get("game_components", [])}
    missing_dependencies = sorted(set(component.dependencies) - installed_ids)
    if missing_dependencies:
        raise HTTPException(409, "请先安装依赖组件：" + "、".join(missing_dependencies))
    if current is None and len(project.get("game_components", [])) >= 12:
        raise HTTPException(409, "每个项目最多安装 12 个组件")
    try:
        installed, items = storage.install_game_component(pid, component.model_dump(), body.effect_asset_ids)
    except (FileConflictError, PathError) as error:
        raise HTTPException(409, str(error)) from None
    return {"component": installed, "items": items}


@router.delete("/projects/{pid}/components/{component_id}")
def remove_game_component(request: Request, pid: str, component_id: str):
    try:
        items = request.app.state.services.storage.remove_game_component(pid, component_id)
    except KeyError:
        raise HTTPException(404, "项目或组件不存在") from None
    except ValueError as error:
        raise HTTPException(409, str(error)) from None
    return {"items": items}

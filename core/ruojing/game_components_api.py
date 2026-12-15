"""Reusable game component catalog and project installation endpoints."""
from pathlib import PurePosixPath
import re
from textwrap import dedent
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
import json

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator

from .component_assets import harbor_components
from .component_assets.tideline import tideline_components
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


PARAM_KEY = r"^[A-Za-z_][A-Za-z0-9_]{0,39}(?:\.[A-Za-z_][A-Za-z0-9_]{0,39}){0,2}$"
JS_IDENTIFIER = r"^[A-Za-z_$][A-Za-z0-9_$]{0,63}$"
PARAM_VALUE_LIMIT = 4000


def param_value_size(value) -> int:
    return len(json.dumps(value, ensure_ascii=False))


class ComponentParam(StrictModel):
    """A configurable mount option. Dotted keys set nested fields, e.g. player.name."""
    key: str = Field(pattern=PARAM_KEY)
    label: str = Field(min_length=1, max_length=40)
    kind: Literal["text", "number", "boolean", "color", "image", "json"]
    default: JsonValue = None
    min: float | None = None
    max: float | None = None
    hint: str = Field(default="", max_length=120)

    @model_validator(mode="after")
    def bounded_default(self):
        if param_value_size(self.default) > PARAM_VALUE_LIMIT:
            raise ValueError("参数默认值过大")
        return self


class ComponentPreview(StrictModel):
    """How to mount a UI component on its own: entry module, exported mount function and default size."""
    entry: str = Field(min_length=1, max_length=180)
    mount: str = Field(pattern=JS_IDENTIFIER)
    stylesheets: list[str] = Field(default_factory=list, max_length=8)
    width: int = Field(default=375, ge=120, le=4096)
    height: int = Field(default=667, ge=120, le=4096)
    # How a page slot shows the component unless the slot overrides it. scale: lay out at the design size and
    # scale down to the slot (fixed layouts); stretch: lay out at the slot's own size (layouts that adapt).
    fit: Literal["scale", "stretch"] = "scale"
    params: list[ComponentParam] = Field(default_factory=list, max_length=24)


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
    preview: ComponentPreview | None = None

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
        if self.preview:
            files = {item.path for item in self.files}
            if self.preview.entry not in files or PurePosixPath(self.preview.entry).suffix not in {".js", ".mjs"}:
                raise ValueError("预览入口须为组件内的 JavaScript 模块")
            if any(sheet not in files or not sheet.endswith(".css") for sheet in self.preview.stylesheets):
                raise ValueError("预览样式表须为组件内的 CSS 文件")
            keys = [param.key for param in self.preview.params]
            if len(set(keys)) != len(keys):
                raise ValueError("组件参数名不能重复")
        return self


class InstallGameComponent(StrictModel):
    component: GameComponent
    effect_asset_ids: list[str] = Field(default_factory=list, max_length=32)


def _rpg_lobby_component() -> GameComponent:
    return GameComponent(
        id="rpg-lobby-ui", name="二次元 RPG 主界面", version="1.1.0", engines=["web"], license="Apache-2.0",
        category="ui", description="带角色展示、资源栏、功能入口与出击按钮的响应式游戏大厅。",
        tags=["二次元", "主界面", "RPG"],
        features=["响应式角色展示区", "资源与体力栏", "功能入口导航", "角色队伍栏", "出击操作"],
        interfaces=["mountRpgLobby(root, options)", "options.characterImage/backgroundImage 为可选资源 URL", "通过 onNavigate(key) 与 onStart() 回调接入游戏"],
        canvas_summary="二次元 RPG 大厅界面，含角色展示、资源栏、功能导航和出击入口。",
        preview=ComponentPreview(
            entry="rpg-lobby.js", mount="mountRpgLobby", stylesheets=["rpg-lobby.css"], width=1280, height=720,
            params=[
                ComponentParam(key="title", label="游戏名", kind="text", default="星界物语"),
                ComponentParam(key="characterName", label="角色名", kind="text", default="星野"),
                ComponentParam(key="subtitle", label="角色副标题", kind="text", default="春日花海 · 角色展示"),
                ComponentParam(key="characterImage", label="角色立绘", kind="image"),
                ComponentParam(key="backgroundImage", label="背景图", kind="image"),
                ComponentParam(key="startLabel", label="出击按钮", kind="text", default="出发"),
                ComponentParam(key="resources", label="资源栏", kind="json", default={"体力": 89, "星晶": 15064, "金币": 5006},
                               hint="名称到数值的对象"),
                ComponentParam(key="team", label="队伍成员", kind="json", default=["队员一", "队员二", "队员三"], hint="名字数组"),
            ]),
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
        id="mini-game-lobby", name="通用小游戏大厅", version="1.2.0", engines=["web"], license="Apache-2.0",
        category="ui", description="适配横竖屏的小游戏大厅，可配置玩家卡、资源、场景、任务、模式、快捷入口和底部导航。",
        tags=["大厅", "开始界面", "休闲", "小游戏"],
        features=[
            "顶部玩家卡与资源栏，可配置资源补充入口和右上角预留宽度",
            "全屏背景与中央场景，支持左右图标入口、红点和倒计时文案",
            "任务进度、模式锁定、开始按钮和可选底部导航",
            "支持精简首页，横屏将开始区放在场景右侧",
            "适配屏幕安全区，update() 刷新时保留键盘焦点",
        ],
        interfaces=[
            "mountMiniGameLobby(root, options) 返回 { update(partial), selectedMode, activeDock, destroy() }",
            "options.title/subtitle/logoImage/backgroundImage/sceneImage/sceneAlt/bestScore/bestScoreLabel/startLabel/footerText",
            "options.player: { name?, avatar?, level?, power?, badge?, key?, clickable? }，默认入口 key 为 profile",
            "options.resources: [{ key, label, value, icon?, glyph?, addable? }]；compactNumbers: false 可关闭万单位缩写",
            "options.sideEntries: { left?: Entry[], right?: Entry[] }；Entry: { key, label, icon?, glyph?, badge?, countdown?, locked? }",
            "Entry.badge 可传 true（红点）、短文本或数字；countdown 由游戏按事件剩余时间更新",
            "options.quest: Entry & { progress? }；options.dock: Entry[]，activeDock 指定当前项",
            "options.modes: [{ key, label, description?, locked? }]，selectedMode 指定默认模式",
            "options.actions: Entry[]，传 false 隐藏；有 onAction 时默认提供 leaderboard 和 settings",
            "onAction(key) 处理玩家、侧栏、任务、次级入口及 add:<resourceKey>；onDock(key) 响应底栏选择",
            "onStart(modeKey)、onSelectMode(modeKey)、onToggleSound(enabled)；提供 onToggleSound 才显示音效开关",
            "options.soundEnabled 控制音效状态，autofocus: true 挂载后优先聚焦开始按钮",
            "options.topRightInset 预留顶部栏右侧像素；可通过 .mini-lobby 上的 --mini-lobby-* CSS 变量适配项目主题",
        ],
        canvas_summary="可用于精简开始页或带玩家状态、场景、任务和导航的横竖屏大厅。",
        preview=ComponentPreview(
            entry="mini-game-lobby.js", mount="mountMiniGameLobby", stylesheets=["mini-game-lobby.css"], width=375, height=667, fit="stretch",
            params=[
                ComponentParam(key="title", label="游戏名", kind="text", default="小游戏"),
                ComponentParam(key="subtitle", label="副标题", kind="text", default="轻点开始，挑战最高分"),
                ComponentParam(key="startLabel", label="开始按钮", kind="text", default="开始游戏"),
                ComponentParam(key="bestScore", label="最高分", kind="number", default=1280, min=0),
                ComponentParam(key="backgroundImage", label="背景图", kind="image"),
                ComponentParam(key="sceneImage", label="中央场景图", kind="image"),
                ComponentParam(key="player.name", label="玩家名", kind="text", default="玩家"),
                ComponentParam(key="player.level", label="玩家等级", kind="number", default=12, min=0),
                ComponentParam(key="resources", label="资源栏", kind="json",
                               default=[{"key": "coin", "label": "金币", "value": 5006, "glyph": "◎"},
                                        {"key": "gem", "label": "钻石", "value": 128, "glyph": "◆", "addable": True}],
                               hint="[{ key, label, value, glyph?, addable? }]"),
                ComponentParam(key="modes", label="游戏模式", kind="json",
                               default=[{"key": "classic", "label": "经典"}, {"key": "endless", "label": "无尽", "locked": True}],
                               hint="[{ key, label, description?, locked? }]"),
                ComponentParam(key="dock", label="底部导航", kind="json",
                               default=[{"key": "home", "label": "首页", "glyph": "⌂"}, {"key": "bag", "label": "背包", "glyph": "▣"}],
                               hint="[{ key, label, glyph? }]"),
                ComponentParam(key="actions", label="右上角入口", kind="json", default=False, hint="false 隐藏，或入口数组"),
            ]),
        agent_instructions=(
            "加载 mini-game-lobby.css，将大厅挂在独立于游戏画布的 DOM 根元素上。开始后隐藏大厅或调用 destroy()。"
            "把存档中的玩家、资源、任务、解锁进度、最高分和音效状态传入，用 update() 刷新变化。"
            "按游戏已有功能配置入口，精简首页可用 actions: false。图标、头像、背景和场景使用项目素材，"
            "红点表示真实待处理状态，倒计时由游戏提供。弹窗关闭后将焦点还给触发按钮。"
            "网页设置 viewport-fit=cover 以使用屏幕安全区，平台悬浮控件可通过 topRightInset 额外留位。"
            "组件适用于网页和 H5。微信原生小游戏可在画布上实现同样的布局与流程。"
            "在 375×667、667×375 和桌面宽屏检查场景、开始按钮和底部导航，确认锁定入口无法触发。"
        ),
        files=[
            ComponentFile(path="mini-game-lobby.js", content=dedent(r"""
                const DEFAULT_ACTIONS = [
                  { key: "leaderboard", label: "排行榜", glyph: "▥" },
                  { key: "settings", label: "设置", glyph: "⚙" },
                ];
                const compactFormatter = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 });

                function entries(value) {
                  return Array.isArray(value) ? value.filter(item => item?.key) : [];
                }

                function resolveSelection(list, key) {
                  return list.find(item => item.key === key && !item.locked) ?? list.find(item => !item.locked);
                }

                function element(tag, className, text) {
                  const node = document.createElement(tag);
                  node.className = className;
                  if (text != null) node.textContent = text;
                  return node;
                }

                function button(className, focusKey, label) {
                  const node = element("button", className, label);
                  node.type = "button";
                  node.dataset.focusKey = focusKey;
                  return node;
                }

                function image(className, src, alt = "") {
                  const node = element("img", className);
                  node.src = src;
                  node.alt = alt;
                  return node;
                }

                function icon(src, glyph, className = "mini-lobby__icon") {
                  if (src) return image(className, src);
                  if (!glyph) return null;
                  const node = element("span", className, glyph);
                  node.setAttribute("aria-hidden", "true");
                  return node;
                }

                function appendBadge(parent, badge) {
                  if (!badge) return;
                  const mark = element("span", "mini-lobby__badge", badge === true ? "" : badge);
                  if (badge === true) mark.classList.add("mini-lobby__badge--dot");
                  mark.setAttribute("aria-hidden", "true");
                  parent.append(mark);
                }

                function accessibleLabel(label, details, badge) {
                  return [label, ...details, badge === true ? "有待查看内容" : badge]
                    .filter(value => value || value === 0).join("，");
                }

                function entryButton(item, className, focusKey, click) {
                  const label = item.label || item.key;
                  const node = button(`mini-lobby__entry ${className}`, focusKey);
                  const graphic = icon(item.icon, item.glyph);
                  if (graphic) node.append(graphic);
                  const copy = element("span", "mini-lobby__entry-copy");
                  copy.append(element("span", "mini-lobby__entry-label", label));
                  const detail = item.locked ? "未解锁" : item.countdown;
                  if (detail) copy.append(element("span", "mini-lobby__detail", detail));
                  node.append(copy);
                  if (item.progress != null) node.append(element("span", "mini-lobby__progress", item.progress));
                  appendBadge(node, item.badge);
                  node.setAttribute("aria-label", accessibleLabel(label, [detail, item.progress], item.badge));
                  node.disabled = Boolean(item.locked);
                  node.addEventListener("click", () => click(item.key));
                  return node;
                }

                export function mountMiniGameLobby(root, options = {}) {
                  if (!(root instanceof HTMLElement)) throw new TypeError("A lobby root element is required");
                  let state = { ...options };
                  let selectedMode = state.selectedMode ?? null;
                  let activeDock = state.activeDock ?? null;
                  const shell = element("main", "mini-lobby");
                  root.replaceChildren(shell);

                  function formatValue(value) {
                    return state.compactNumbers !== false && Number.isFinite(value) && Math.abs(value) >= 10000
                      ? `${compactFormatter.format(value / 10000)}万` : value;
                  }

                  function action(key) {
                    state.onAction?.(key);
                  }

                  function renderPlayer(player) {
                    const name = player.name || "玩家";
                    const key = player.key || "profile";
                    const clickable = player.clickable !== false && typeof state.onAction === "function";
                    const card = clickable ? button("mini-lobby__player", "player") : element("div", "mini-lobby__player");
                    const avatar = icon(player.avatar, Array.from(name)[0], "mini-lobby__avatar");
                    if (avatar) card.append(avatar);
                    const copy = element("span", "mini-lobby__player-copy");
                    copy.append(element("strong", "mini-lobby__player-name", name));
                    const stats = [player.level != null ? `Lv.${player.level}` : "",
                      player.power != null ? `战力 ${formatValue(player.power)}` : ""].filter(Boolean);
                    if (stats.length) copy.append(element("span", "mini-lobby__detail", stats.join(" · ")));
                    card.append(copy);
                    appendBadge(card, player.badge);
                    if (clickable) {
                      card.setAttribute("aria-label", accessibleLabel(name, stats, player.badge));
                      card.addEventListener("click", () => action(key));
                    } else if (player.badge) {
                      card.append(element("span", "mini-lobby__sr", player.badge === true ? "有待查看内容" : player.badge));
                    }
                    return card;
                  }

                  function renderHud(resources) {
                    const hud = element("header", "mini-lobby__hud");
                    if (state.player) hud.append(renderPlayer(state.player));
                    if (resources.length) {
                      const list = element("ul", "mini-lobby__resources");
                      list.setAttribute("aria-label", "游戏资源");
                      for (const resource of resources) {
                        const label = resource.label || resource.key;
                        const pill = element("li", "mini-lobby__resource");
                        const graphic = icon(resource.icon, resource.glyph);
                        const balance = element("span", "mini-lobby__balance");
                        balance.title = label;
                        if (graphic) balance.append(graphic);
                        balance.append(element("span", graphic ? "mini-lobby__sr" : "mini-lobby__detail", label),
                          element("strong", "mini-lobby__value", formatValue(resource.value)));
                        pill.append(balance);
                        if (resource.addable && typeof state.onAction === "function") {
                          const add = button("mini-lobby__resource-add", `add:${resource.key}`, "+");
                          add.title = `补充${label}`;
                          add.setAttribute("aria-label", add.title);
                          add.addEventListener("click", () => action(`add:${resource.key}`));
                          pill.append(add);
                        }
                        list.append(pill);
                      }
                      hud.append(list);
                    }
                    if (typeof state.onToggleSound === "function") {
                      const enabled = state.soundEnabled !== false;
                      const sound = button("mini-lobby__chip mini-lobby__sound", "sound", enabled ? "音效 开" : "音效 关");
                      sound.setAttribute("aria-label", "音效");
                      sound.setAttribute("aria-pressed", String(enabled));
                      sound.addEventListener("click", () => {
                        state.soundEnabled = !enabled;
                        render();
                        state.onToggleSound(!enabled);
                      });
                      hud.append(sound);
                    }
                    return hud;
                  }

                  function renderRail(items, side, label) {
                    const rail = element("nav", `mini-lobby__rail mini-lobby__rail--${side}`);
                    rail.setAttribute("aria-label", label);
                    for (const item of items) rail.append(entryButton(item, "", `side:${side}:${item.key}`, action));
                    return rail;
                  }

                  function renderStage(left, right) {
                    const stage = element("div", "mini-lobby__stage");
                    const hero = element("section", "mini-lobby__hero");
                    if (state.logoImage) hero.append(image("mini-lobby__logo", state.logoImage));
                    hero.append(element("h1", "mini-lobby__title", state.title || "小游戏"));
                    if (state.subtitle) hero.append(element("p", "mini-lobby__subtitle", state.subtitle));
                    if (state.sceneImage) hero.append(image("mini-lobby__scene", state.sceneImage, state.sceneAlt ?? ""));
                    if (state.bestScore != null) {
                      hero.append(element("p", "mini-lobby__best", `${state.bestScoreLabel || "最高分"}  ${state.bestScore}`));
                    }
                    if (left.length) stage.append(renderRail(left, "left", "左侧快捷入口"));
                    stage.append(hero);
                    if (right.length) stage.append(renderRail(right, "right", "右侧快捷入口"));
                    return stage;
                  }

                  function renderModes(modes) {
                    const group = element("div", "mini-lobby__modes");
                    group.setAttribute("role", "group");
                    group.setAttribute("aria-label", "选择模式");
                    for (const item of modes) {
                      const option = button("mini-lobby__mode", `mode:${item.key}`);
                      option.append(element("span", "mini-lobby__mode-label", item.label || item.key));
                      const detail = item.locked ? "未解锁" : item.description;
                      if (detail) option.append(element("span", "mini-lobby__detail", detail));
                      option.disabled = Boolean(item.locked);
                      option.setAttribute("aria-pressed", String(item.key === selectedMode));
                      option.addEventListener("click", () => {
                        selectedMode = item.key;
                        render();
                        state.onSelectMode?.(item.key);
                      });
                      group.append(option);
                    }
                    return group;
                  }

                  function renderControls(modes, actions) {
                    const controls = element("div", "mini-lobby__controls");
                    if (state.quest?.key) controls.append(entryButton(state.quest, "mini-lobby__quest", `quest:${state.quest.key}`, action));
                    if (modes.length) controls.append(renderModes(modes));

                    const commands = element("div", "mini-lobby__commands");
                    const start = button("mini-lobby__start", "start", state.startLabel || "开始游戏");
                    start.disabled = modes.length > 0 && selectedMode == null;
                    start.addEventListener("click", () => state.onStart?.(selectedMode));
                    commands.append(start);
                    if (actions.length === 2) commands.classList.add("mini-lobby__commands--flank");
                    for (const item of actions) commands.append(entryButton(item, "mini-lobby__action", `action:${item.key}`, action));
                    controls.append(commands);
                    if (state.footerText) controls.append(element("p", "mini-lobby__footer", state.footerText));
                    return controls;
                  }

                  function renderDock(items) {
                    const dock = element("nav", "mini-lobby__dock");
                    dock.setAttribute("aria-label", "大厅导航");
                    for (const item of items) {
                      const tab = entryButton(item, "mini-lobby__tab", `dock:${item.key}`, key => {
                        if (key !== activeDock) {
                          activeDock = key;
                          render();
                        }
                        state.onDock?.(key);
                      });
                      if (item.key === activeDock) tab.setAttribute("aria-current", "true");
                      dock.append(tab);
                    }
                    return dock;
                  }

                  function focusControl(key) {
                    const controls = [...shell.querySelectorAll("button:enabled")];
                    const target = controls.find(node => node.dataset.focusKey === key)
                      ?? controls.find(node => node.dataset.focusKey === "start") ?? controls[0];
                    target?.focus({ preventScroll: target.dataset.focusKey === key });
                  }

                  function render() {
                    const active = root.ownerDocument.activeElement;
                    const focusedKey = shell.contains(active) ? active.dataset.focusKey : null;
                    const dockScroll = shell.querySelector(".mini-lobby__dock")?.scrollLeft ?? 0;
                    const modes = entries(state.modes);
                    const resources = entries(state.resources);
                    const left = entries(state.sideEntries?.left);
                    const right = entries(state.sideEntries?.right);
                    const dockItems = entries(state.dock);
                    const actions = state.actions == null && typeof state.onAction === "function"
                      ? DEFAULT_ACTIONS : entries(state.actions);
                    selectedMode = resolveSelection(modes, selectedMode)?.key ?? null;
                    activeDock = resolveSelection(dockItems, activeDock)?.key ?? null;

                    if (state.backgroundImage) {
                      shell.style.setProperty("--mini-lobby-background", `url("${CSS.escape(String(state.backgroundImage))}")`);
                    } else {
                      shell.style.removeProperty("--mini-lobby-background");
                    }
                    const inset = Number.isFinite(state.topRightInset) ? Math.max(0, state.topRightInset) : 0;
                    shell.style.setProperty("--mini-lobby-top-right-inset", `${inset}px`);
                    shell.classList.toggle("mini-lobby--compact",
                      !(state.player || resources.length || left.length || right.length || dockItems.length || state.quest?.key || state.sceneImage));

                    const hud = renderHud(resources);
                    const layout = element("div", "mini-lobby__layout");
                    layout.append(renderStage(left, right), renderControls(modes, actions));
                    const dock = dockItems.length ? renderDock(dockItems) : null;
                    const parts = [hud.childElementCount ? hud : null, layout, dock];
                    shell.replaceChildren(...parts.filter(Boolean));
                    if (dock) dock.scrollLeft = dockScroll;
                    if (focusedKey) focusControl(focusedKey);
                  }

                  render();
                  if (state.autofocus === true) focusControl("start");

                  return {
                    update(next = {}) {
                      state = { ...state, ...next };
                      if ("selectedMode" in next) selectedMode = next.selectedMode;
                      if ("activeDock" in next) activeDock = next.activeDock;
                      render();
                    },
                    get selectedMode() { return selectedMode; },
                    get activeDock() { return activeDock; },
                    destroy() { shell.remove(); },
                  };
                }
                """)),
            ComponentFile(path="mini-game-lobby.css", content=dedent("""\
                .mini-lobby {
                  --mini-lobby-ink: #f5fbf7;
                  --mini-lobby-muted: #d4e6e1;
                  --mini-lobby-accent: #ffd181;
                  --mini-lobby-accent-ink: #332312;
                  --mini-lobby-surface: rgb(13 40 39 / 90%);
                  --mini-lobby-border: rgb(216 245 230 / 32%);
                  --mini-lobby-badge: #ff716e;
                  --mini-lobby-gap: 12px;
                  --mini-lobby-spacing: 12px;
                  box-sizing: border-box;
                  display: flex;
                  flex-direction: column;
                  gap: var(--mini-lobby-gap);
                  min-height: 100vh;
                  min-height: 100dvh;
                  padding: max(var(--mini-lobby-spacing), env(safe-area-inset-top))
                    max(var(--mini-lobby-spacing), env(safe-area-inset-right))
                    max(var(--mini-lobby-spacing), env(safe-area-inset-bottom))
                    max(var(--mini-lobby-spacing), env(safe-area-inset-left));
                  color: var(--mini-lobby-ink);
                  background-color: var(--mini-lobby-base, #17343a);
                  background-image: linear-gradient(180deg, #091d24bb, #091d2414 32%, #091d241a 62%, #091d24ec),
                    var(--mini-lobby-background, none);
                  background-position: center, var(--mini-lobby-background-position, center);
                  background-size: cover;
                  font-family: var(--mini-lobby-font, Nunito, "PingFang SC", "Microsoft YaHei", system-ui, sans-serif);
                  text-align: center;
                }
                .mini-lobby *, .mini-lobby *::before, .mini-lobby *::after { box-sizing: inherit; }
                .mini-lobby button {
                  min-width: 0;
                  min-height: 44px;
                  border: 1px solid var(--mini-lobby-border);
                  border-radius: 8px;
                  padding: 6px 8px;
                  color: inherit;
                  background: var(--mini-lobby-surface);
                  font: inherit;
                  cursor: pointer;
                  touch-action: manipulation;
                }
                .mini-lobby button:focus-visible {
                  outline: 2px solid var(--mini-lobby-accent);
                  outline-offset: 2px;
                }
                .mini-lobby button:disabled { cursor: not-allowed; opacity: .64; }
                .mini-lobby :where(button, .mini-lobby__value, .mini-lobby__player-name) { overflow-wrap: anywhere; }
                .mini-lobby__sr {
                  position: absolute;
                  width: 1px;
                  height: 1px;
                  padding: 0;
                  overflow: hidden;
                  clip-path: inset(50%);
                  white-space: nowrap;
                }
                .mini-lobby__hud, .mini-lobby__layout {
                  width: min(100%, 1320px);
                  align-self: center;
                }
                .mini-lobby__hud, .mini-lobby__resources {
                  display: flex;
                  flex-wrap: wrap;
                  align-items: center;
                  gap: 6px;
                }
                .mini-lobby__hud {
                  padding-inline-end: min(var(--mini-lobby-top-right-inset, 0px), max(0px, calc(100% - 150px)));
                }
                .mini-lobby__player {
                  position: relative;
                  display: flex;
                  align-items: center;
                  gap: 8px;
                  min-width: 0;
                  max-width: min(240px, 100%);
                  padding: 5px 8px;
                  border: 1px solid var(--mini-lobby-border);
                  border-radius: 8px;
                  background: var(--mini-lobby-surface);
                  text-align: start;
                }
                .mini-lobby .mini-lobby__player:has(.mini-lobby__badge) { padding-inline-end: 16px; }
                .mini-lobby__avatar {
                  display: grid;
                  flex: 0 0 32px;
                  place-items: center;
                  width: 32px;
                  height: 32px;
                  border: 1px solid var(--mini-lobby-border);
                  border-radius: 6px;
                  background: #5a997d40;
                  object-fit: cover;
                  font-weight: 800;
                }
                .mini-lobby__player-copy, .mini-lobby__entry-copy { display: grid; gap: 2px; min-width: 0; }
                .mini-lobby__player-name { font-size: .875rem; }
                .mini-lobby__resources { min-width: 0; max-width: 100%; margin: 0; padding: 0; list-style: none; }
                .mini-lobby__resource {
                  display: flex;
                  align-items: center;
                  max-width: 100%;
                  min-height: 44px;
                  border: 1px solid var(--mini-lobby-border);
                  border-radius: 8px;
                  background: var(--mini-lobby-surface);
                }
                .mini-lobby__balance { display: flex; align-items: center; gap: 6px; min-width: 0; padding: 0 8px; }
                .mini-lobby__balance .mini-lobby__icon { width: 18px; height: 18px; font-size: 1rem; }
                .mini-lobby__value { font-size: .9375rem; font-variant-numeric: tabular-nums; }
                .mini-lobby button.mini-lobby__resource-add {
                  flex: 0 0 44px;
                  border: 0;
                  border-inline-start: 1px solid var(--mini-lobby-border);
                  background: transparent;
                  color: var(--mini-lobby-accent);
                  font-size: 1.25rem;
                  font-weight: 700;
                }
                .mini-lobby .mini-lobby__sound { margin-inline-start: auto; font-size: .8125rem; white-space: nowrap; }
                .mini-lobby__layout {
                  flex: 1 0 auto;
                  display: grid;
                  grid-template: 1fr auto / minmax(0, 1fr);
                  align-items: stretch;
                  gap: var(--mini-lobby-gap);
                }
                .mini-lobby--compact .mini-lobby__layout {
                  grid-template-rows: auto auto;
                  align-content: center;
                  gap: 20px;
                }
                .mini-lobby__stage {
                  display: grid;
                  grid-template-columns: auto minmax(0, 1fr) auto;
                  align-items: center;
                }
                .mini-lobby__hero {
                  grid-column: 2;
                  display: grid;
                  justify-items: center;
                  gap: 6px;
                  min-width: 0;
                  padding-block: 4px;
                  overflow-wrap: anywhere;
                  text-shadow: 0 2px 8px #091d24, 0 0 16px #091d2480;
                }
                .mini-lobby__title { margin: 0; font-size: 2rem; font-weight: 900; line-height: 1.12; }
                .mini-lobby__subtitle { margin: 0; color: var(--mini-lobby-ink); font-size: .875rem; }
                .mini-lobby__logo, .mini-lobby__scene { display: block; width: 100%; object-fit: contain; }
                .mini-lobby__logo { max-width: 220px; height: clamp(42px, 12dvh, 100px); }
                .mini-lobby__scene { max-width: 720px; height: clamp(96px, 24dvh, 360px); }
                .mini-lobby__best {
                  margin: 0;
                  padding: 4px 10px;
                  border: 1px solid var(--mini-lobby-border);
                  border-radius: 8px;
                  background: var(--mini-lobby-surface);
                  font-size: .875rem;
                  font-weight: 700;
                  font-variant-numeric: tabular-nums;
                }
                .mini-lobby__rail { display: grid; gap: 6px; width: clamp(53px, 16vw, 78px); }
                .mini-lobby__rail--left { grid-column: 1; margin-inline-end: 6px; }
                .mini-lobby__rail--right { grid-column: 3; margin-inline-start: 6px; }
                .mini-lobby .mini-lobby__entry {
                  position: relative;
                  display: flex;
                  flex-direction: column;
                  align-items: center;
                  justify-content: center;
                  gap: 3px;
                  padding: 6px;
                  font-size: .8125rem;
                  line-height: 1.15;
                }
                .mini-lobby .mini-lobby__entry:has(.mini-lobby__badge:not(.mini-lobby__badge--dot)) { padding-block-start: 15px; }
                .mini-lobby__rail .mini-lobby__entry { min-height: 54px; }
                .mini-lobby__icon {
                  display: grid;
                  place-items: center;
                  flex: 0 0 auto;
                  width: 22px;
                  height: 22px;
                  font-size: 1.25rem;
                  line-height: 1;
                  object-fit: contain;
                }
                .mini-lobby__entry-label { font-weight: 700; }
                .mini-lobby__detail { color: var(--mini-lobby-muted); font-size: .75rem; line-height: 1.2; }
                .mini-lobby__badge {
                  position: absolute;
                  inset-block-start: 3px;
                  inset-inline-end: 3px;
                  max-width: calc(100% - 6px);
                  border-radius: 6px;
                  padding: 1px 4px;
                  color: #3f1418;
                  background: var(--mini-lobby-badge);
                  font-size: .625rem;
                  font-weight: 900;
                  line-height: 1.2;
                  white-space: nowrap;
                }
                .mini-lobby__badge--dot { width: 8px; height: 8px; padding: 0; box-shadow: 0 0 0 1px #261b1d; }
                .mini-lobby__controls {
                  width: min(100%, 460px);
                  justify-self: center;
                  display: grid;
                  align-content: center;
                  gap: 8px;
                }
                .mini-lobby .mini-lobby__quest { flex-direction: row; justify-content: flex-start; gap: 8px; padding-inline: 10px; text-align: start; }
                .mini-lobby__progress { margin-inline-start: auto; color: var(--mini-lobby-accent); font-weight: 700; }
                .mini-lobby__modes {
                  display: grid;
                  grid-template-columns: repeat(auto-fit, minmax(min(88px, 100%), 1fr));
                  gap: 6px;
                }
                .mini-lobby__commands { display: flex; flex-wrap: wrap; gap: 6px; }
                .mini-lobby__action { flex: 1 1 88px; }
                .mini-lobby .mini-lobby__mode { display: grid; align-content: center; gap: 2px; font-size: .875rem; }
                .mini-lobby__mode[aria-pressed="true"] { border-color: var(--mini-lobby-accent); }
                .mini-lobby__mode[aria-pressed="true"] .mini-lobby__mode-label::before { content: "✓ "; }
                .mini-lobby__mode-label { font-weight: 700; }
                .mini-lobby .mini-lobby__start {
                  flex: 1 0 100%;
                  min-height: 56px;
                  border-color: var(--mini-lobby-accent);
                  color: var(--mini-lobby-accent-ink);
                  background: var(--mini-lobby-accent);
                  font-size: 1.25rem;
                  font-weight: 900;
                  box-shadow: 0 3px 0 #62462a;
                }
                .mini-lobby__start:enabled:active { transform: translateY(2px); }
                .mini-lobby__footer { margin: 0; color: var(--mini-lobby-muted); font-size: .75rem; }
                .mini-lobby__dock {
                  display: flex;
                  align-self: center;
                  gap: 4px;
                  width: min(100%, 760px);
                  padding: 5px 3px 3px;
                  border-block-start: 1px solid var(--mini-lobby-border);
                  overflow-x: auto;
                }
                .mini-lobby__dock .mini-lobby__tab { flex: 1 0 48px; }
                .mini-lobby__tab[aria-current] { border-color: var(--mini-lobby-accent); color: var(--mini-lobby-accent); }
                @media (hover: hover) {
                  .mini-lobby button:enabled:hover { border-color: var(--mini-lobby-accent); }
                  .mini-lobby .mini-lobby__start:enabled:hover { filter: brightness(1.07); }
                }
                @media (orientation: portrait) {
                  .mini-lobby:not(.mini-lobby--compact) .mini-lobby__commands--flank {
                    display: grid;
                    grid-template-columns: minmax(0, 1fr) minmax(0, 2.4fr) minmax(0, 1fr);
                  }
                  .mini-lobby:not(.mini-lobby--compact) .mini-lobby__commands--flank .mini-lobby__start { grid-area: 1 / 2; }
                  .mini-lobby:not(.mini-lobby--compact) .mini-lobby__commands--flank .mini-lobby__action:nth-child(2) { grid-area: 1 / 1; }
                  .mini-lobby:not(.mini-lobby--compact) .mini-lobby__commands--flank .mini-lobby__action:nth-child(3) { grid-area: 1 / 3; }
                }
                @media (orientation: landscape) and (min-width: 600px) {
                  .mini-lobby:not(.mini-lobby--compact) .mini-lobby__layout {
                    grid-template: 1fr / minmax(0, 1fr) minmax(208px, 28%);
                    gap: 16px;
                  }
                  .mini-lobby:not(.mini-lobby--compact) .mini-lobby__controls { align-self: end; }
                  .mini-lobby__scene { height: clamp(80px, 42dvh, 540px); }
                }
                @media (orientation: landscape) and (min-width: 600px) and (max-height: 500px) {
                  .mini-lobby { --mini-lobby-gap: 8px; --mini-lobby-spacing: 8px; }
                  .mini-lobby--compact .mini-lobby__layout {
                    max-width: 880px;
                    grid-template: auto / repeat(2, minmax(0, 1fr));
                    align-items: center;
                  }
                  .mini-lobby__title { font-size: 1.625rem; }
                  .mini-lobby__scene { height: clamp(70px, 27dvh, 140px); }
                  .mini-lobby .mini-lobby__start { min-height: 50px; }
                  .mini-lobby .mini-lobby__tab { flex-direction: row; gap: 5px; }
                }
                @media (min-width: 900px) and (min-height: 501px) {
                  .mini-lobby { --mini-lobby-gap: 18px; --mini-lobby-spacing: 20px; }
                  .mini-lobby__title { font-size: 3rem; }
                  .mini-lobby__rail { gap: 10px; }
                  .mini-lobby__rail .mini-lobby__entry { min-height: 66px; }
                }
                @media (prefers-reduced-motion: reduce) {
                  .mini-lobby__start:enabled:active { transform: none; }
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
    *(GameComponent.model_validate(package) for package in harbor_components()),
    *(GameComponent.model_validate(package) for package in tideline_components()),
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
        # A valid component with embedded art can exceed the editor's 200k character
        # preview. Validate the complete contents and digest from the same snapshot.
        raw, revision = storage.read_game_bytes_snapshot(pid, component["manifest_path"])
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

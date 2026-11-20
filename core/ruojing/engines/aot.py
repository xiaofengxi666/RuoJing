"""Minimal Rust AOT bridge: one deterministic core, WebAssembly and Windows x64 hosts.

The first version deliberately uses no wasm-bindgen, sidecar or third-party runtime. Browser and native
hosts call the same C ABI exports; run compares deterministic snapshots before the existing preview smoke.
"""
import html
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

from ..config import find_executable
from ..process_env import child_environment
from .base import BuildResult, Engine, run_process, write_if_missing
from .web import WebEngine

WASM_TARGET = "wasm32-unknown-unknown"
WINDOWS_TARGET = "x86_64-pc-windows-msvc"
TARGETS = {"web", "windows"}
CARGO_TOML = """[package]
name = "ruojing_aot_game"
version = "0.1.0"
edition = "2021"

[lib]
crate-type = ["cdylib", "rlib"]

[[bin]]
name = "ruojing_aot_host"
path = "src/main.rs"

[dependencies]

[profile.release]
opt-level = "s"
lto = true
codegen-units = 1
panic = "abort"
"""
CARGO_LOCK = """version = 4

[[package]]
name = "ruojing_aot_game"
version = "0.1.0"
"""
RUST_CORE = r'''#![cfg_attr(target_arch = "wasm32", no_std)]

pub const WIDTH: i32 = 640;
pub const HEIGHT: i32 = 360;

#[derive(Clone, Copy)]
pub struct Game {
    pub player_x: i32,
    pub player_y: i32,
    pub target_x: i32,
    pub target_y: i32,
    pub score: u32,
    pub ticks: u32,
    random: u32,
}

impl Game {
    pub const fn new() -> Self {
        Self { player_x: 80, player_y: 180, target_x: 160, target_y: 180,
               score: 0, ticks: 0, random: 0x6d2b79f5 }
    }

    pub fn tick(&mut self, input_x: i32, input_y: i32) {
        let ix = input_x.clamp(-1, 1);
        let iy = input_y.clamp(-1, 1);
        let speed = if ix != 0 && iy != 0 { 3 } else { 4 };
        self.player_x = (self.player_x + ix * speed).clamp(16, WIDTH - 16);
        self.player_y = (self.player_y + iy * speed).clamp(16, HEIGHT - 16);
        self.ticks = self.ticks.wrapping_add(1);
        if (self.player_x - self.target_x).abs() <= 20 && (self.player_y - self.target_y).abs() <= 20 {
            self.score = self.score.wrapping_add(1);
            self.random = self.random.wrapping_mul(1664525).wrapping_add(1013904223);
            self.target_x = 32 + (self.random as usize % (WIDTH as usize - 64)) as i32;
            self.random = self.random.wrapping_mul(1664525).wrapping_add(1013904223);
            self.target_y = 32 + (self.random as usize % (HEIGHT as usize - 64)) as i32;
        }
    }

    pub fn state_hash(&self) -> u32 {
        let mut hash = 0x811c9dc5u32;
        for value in [self.player_x as u32, self.player_y as u32, self.target_x as u32,
                      self.target_y as u32, self.score, self.ticks] {
            for byte in value.to_le_bytes() {
                hash = (hash ^ byte as u32).wrapping_mul(0x01000193);
            }
        }
        hash
    }
}

pub fn demo() -> Game {
    let mut game = Game::new();
    for tick in 0..240 {
        let (x, y) = match tick {
            0..=59 => (1, 0),
            60..=119 => (0, 1),
            120..=179 => (-1, 0),
            _ => (0, -1),
        };
        game.tick(x, y);
    }
    game
}

#[cfg(target_arch = "wasm32")]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    core::arch::wasm32::unreachable()
}

static mut GAME: Game = Game::new();

#[allow(static_mut_refs)]
fn game() -> &'static mut Game {
    unsafe { &mut GAME }
}

#[no_mangle]
pub extern "C" fn rj_abi_version() -> u32 { 1 }

#[no_mangle]
pub extern "C" fn rj_reset() { *game() = Game::new(); }

#[no_mangle]
pub extern "C" fn rj_tick(input_x: i32, input_y: i32) { game().tick(input_x, input_y); }

#[no_mangle]
pub extern "C" fn rj_demo() -> u32 {
    *game() = demo();
    game().state_hash()
}

#[no_mangle]
pub extern "C" fn rj_state_hash() -> u32 { game().state_hash() }
#[no_mangle]
pub extern "C" fn rj_player_x() -> i32 { game().player_x }
#[no_mangle]
pub extern "C" fn rj_player_y() -> i32 { game().player_y }
#[no_mangle]
pub extern "C" fn rj_target_x() -> i32 { game().target_x }
#[no_mangle]
pub extern "C" fn rj_target_y() -> i32 { game().target_y }
#[no_mangle]
pub extern "C" fn rj_score() -> u32 { game().score }
#[no_mangle]
pub extern "C" fn rj_ticks() -> u32 { game().ticks }
#[no_mangle]
pub extern "C" fn rj_world_width() -> i32 { WIDTH }
#[no_mangle]
pub extern "C" fn rj_world_height() -> i32 { HEIGHT }
'''
RUST_HOST = r'''#![cfg_attr(target_os = "windows", windows_subsystem = "windows")]
use ruojing_aot_game::{rj_abi_version, rj_demo, rj_score, rj_ticks, rj_player_x, rj_player_y};

#[cfg(target_os = "windows")]
mod windows;

fn main() {
    assert_eq!(rj_abi_version(), 1, "unsupported AOT ABI");
    let args: Vec<_> = std::env::args_os().skip(1).collect();
    if args.first().is_some_and(|arg| arg == "--smoke") && args.len() == 1 {
        smoke();
        return;
    }
    #[cfg(target_os = "windows")]
    {
        let result = if args.is_empty() {
            windows::run(None)
        } else if args.len() == 2 && args[0] == "--window-smoke" {
            windows::run(Some(std::path::Path::new(&args[1])))
        } else {
            Err("usage: game.exe [--smoke | --window-smoke screenshot.bmp]".into())
        };
        if let Err(error) = result {
            eprintln!("{error}");
            if args.is_empty() { windows::show_error(&error); }
            std::process::exit(1);
        }
    }
    #[cfg(not(target_os = "windows"))]
    { eprintln!("The graphical host requires Windows x64"); std::process::exit(1); }
}

fn smoke() {
    let hash = rj_demo();
    println!(
        "RUOJING_AOT {{\"platform\":\"windows\",\"hash\":{},\"score\":{},\"ticks\":{},\"player_x\":{},\"player_y\":{}}}",
        hash, rj_score(), rj_ticks(), rj_player_x(), rj_player_y()
    );
    if rj_score() == 0 || rj_ticks() != 240 {
        eprintln!("AOT deterministic demo did not reach its expected progress");
        std::process::exit(1);
    }
}
'''
WEB_INDEX = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
  <title>{name} · AOT</title>
  <link rel="stylesheet" href="./style.css">
</head>
<body>
  <main>
    <header><strong>{name}</strong><span>Rust AOT · WebAssembly</span></header>
    <canvas id="game" width="640" height="360" aria-label="AOT 游戏画布"></canvas>
    <nav aria-label="游戏控制"><button id="pause" type="button">暂停</button><button id="restart" type="button">重新开始</button></nav>
    <p id="status">正在加载 WebAssembly…</p>
  </main>
  <script type="module" src="./main.js"></script>
</body>
</html>
"""
WEB_STYLE = """* { box-sizing: border-box; }
html, body { margin: 0; min-height: 100%; background: #0d1220; color: #eaf2ff; font-family: system-ui, sans-serif; }
body { display: grid; place-items: center; padding: 20px; }
main { width: min(960px, 100%); }
header { display: flex; justify-content: space-between; gap: 16px; margin-bottom: 12px; }
header span, p { color: #9eb2d0; font-size: 14px; }
canvas { display: block; width: 100%; height: auto; border: 1px solid #293957; border-radius: 12px; background: #111a2c; touch-action: none; }
nav { display: flex; gap: 12px; margin-top: 12px; }
button { padding: 10px 20px; border: 1px solid #536b91; border-radius: 8px; background: #1c2b45; color: #eaf2ff; font: inherit; cursor: pointer; }
button:focus-visible { outline: 3px solid #62d6ff; outline-offset: 2px; }
"""
WEB_MAIN = r'''const canvas = document.getElementById('game');
const context = canvas.getContext('2d');
const status = document.getElementById('status');
const response = await fetch('./game.wasm');
if (!response.ok) throw new Error(`WebAssembly HTTP ${response.status}`);
const { instance } = await WebAssembly.instantiate(await response.arrayBuffer(), {});
const core = instance.exports;
for (const name of ['rj_abi_version', 'rj_reset', 'rj_tick', 'rj_world_width', 'rj_world_height',
                    'rj_player_x', 'rj_player_y', 'rj_target_x', 'rj_target_y', 'rj_score', 'rj_ticks']) {
  if (typeof core[name] !== 'function') throw new Error(`缺少 AOT 导出 ${name}`);
}
if (core.rj_abi_version() !== 1) throw new Error('不支持的 AOT ABI 版本');
const width = core.rj_world_width();
const height = core.rj_world_height();
canvas.width = width;
canvas.height = height;
const keys = new Set();
let pointer = null;
let paused = false;
const controls = new Set(['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'KeyA', 'KeyD', 'KeyW', 'KeyS']);
function restart() {
  core.rj_reset(); keys.clear(); pointer = null; paused = false; accumulated = 0; previous = performance.now();
}
function togglePause() {
  paused = !paused; keys.clear(); pointer = null; accumulated = 0; previous = performance.now();
}
document.getElementById('restart').addEventListener('click', restart);
document.getElementById('pause').addEventListener('click', togglePause);
addEventListener('keydown', event => {
  if (controls.has(event.code)) { event.preventDefault(); keys.add(event.code); paused = false; }
  if (['KeyR', 'KeyP', 'Escape'].includes(event.code)) {
    event.preventDefault();
    if (!event.repeat) { if (event.code === 'KeyR') restart(); else togglePause(); }
  }
});
addEventListener('keyup', event => keys.delete(event.code));
const release = () => { keys.clear(); pointer = null; paused = true; };
addEventListener('blur', release);
document.addEventListener('visibilitychange', () => { if (document.hidden) release(); });
function point(event) {
  const rect = canvas.getBoundingClientRect();
  return { x: (event.clientX - rect.left) * width / rect.width, y: (event.clientY - rect.top) * height / rect.height };
}
canvas.addEventListener('pointerdown', event => {
  pointer = point(event); paused = false; canvas.setPointerCapture(event.pointerId);
});
canvas.addEventListener('pointermove', event => { if (pointer) pointer = point(event); });
for (const name of ['pointerup', 'pointercancel', 'lostpointercapture']) canvas.addEventListener(name, () => { pointer = null; });
function input() {
  let x = Number(keys.has('ArrowRight') || keys.has('KeyD')) - Number(keys.has('ArrowLeft') || keys.has('KeyA'));
  let y = Number(keys.has('ArrowDown') || keys.has('KeyS')) - Number(keys.has('ArrowUp') || keys.has('KeyW'));
  if (pointer) {
    const dx = pointer.x - core.rj_player_x();
    const dy = pointer.y - core.rj_player_y();
    x = Math.abs(dx) > 3 ? Math.sign(dx) : 0;
    y = Math.abs(dy) > 3 ? Math.sign(dy) : 0;
  }
  return [x, y];
}
function draw() {
  context.fillStyle = '#111a2c';
  context.fillRect(0, 0, width, height);
  context.fillStyle = '#ffd166';
  context.beginPath(); context.arc(core.rj_target_x(), core.rj_target_y(), 10, 0, Math.PI * 2); context.fill();
  context.fillStyle = '#62d6ff';
  context.beginPath(); context.arc(core.rj_player_x(), core.rj_player_y(), 16, 0, Math.PI * 2); context.fill();
  context.fillStyle = '#eaf2ff'; context.font = '16px system-ui';
  context.fillText(`得分 ${core.rj_score()} · 帧 ${core.rj_ticks()}`, 18, 28);
  status.textContent = paused ? '已暂停 · 按方向键、P 或触碰画面继续' : '方向键 / WASD / 触控移动 · P 暂停 · R 重开';
  document.getElementById('pause').textContent = paused ? '继续' : '暂停';
}
window.__ruojingInspect = () => ({
  ready: true, runtime: 'web-wasm', score: core.rj_score(), ticks: core.rj_ticks(),
  player: { x: core.rj_player_x(), y: core.rj_player_y() },
  target: { x: core.rj_target_x(), y: core.rj_target_y() }, paused,
});
core.rj_reset();
let previous = performance.now();
let accumulated = 0;
function frame(now) {
  accumulated += Math.min((now - previous) / 1000, 0.1);
  previous = now;
  while (accumulated >= 1 / 60) {
    if (!paused) core.rj_tick(...input());
    accumulated -= 1 / 60;
  }
  draw();
  requestAnimationFrame(frame);
}
draw();
document.documentElement.dataset.aotReady = 'true';
requestAnimationFrame(frame);
'''
WEB_SMOKE = r'''import fs from 'node:fs';
const file = process.argv[2];
if (!file) throw new Error('usage: node smoke.mjs path/to/game.wasm');
const bytes = fs.readFileSync(file);
if (!WebAssembly.validate(bytes)) throw new Error('invalid WebAssembly module');
const { instance } = await WebAssembly.instantiate(bytes, {});
const core = instance.exports;
if (core.rj_abi_version() !== 1) throw new Error('unsupported AOT ABI');
const result = {
  platform: 'web', hash: core.rj_demo() >>> 0, score: core.rj_score(),
  ticks: core.rj_ticks(), player_x: core.rj_player_x(), player_y: core.rj_player_y(),
};
console.log('RUOJING_AOT ' + JSON.stringify(result));
if (result.score === 0 || result.ticks !== 240) process.exitCode = 1;
'''
SOURCES = ("Cargo.toml", "Cargo.lock", "src/lib.rs", "src/main.rs", "web/index.html", "web/main.js", "web/style.css", "web/smoke.mjs")
WINDOW_SMOKE_CHECKS = {"movement", "collection", "pause", "restart", "collision", "focus_release", "render"}


class AOTEngine(Engine):
    id = "aot"
    name = "AOT 跨平台运行时 (Rust)"
    dimensions = ("2d",)
    guide_file = "aot.md"
    browser_smoke = True

    def executable(self) -> str | None:
        return self.cargo()

    def cargo(self) -> str | None:
        return find_executable("", "RUOJING_CARGO", ["cargo"])

    def rustc(self) -> str | None:
        return find_executable("", "RUOJING_RUSTC", ["rustc"])

    def rustup(self) -> str | None:
        return find_executable("", "RUOJING_RUSTUP", ["rustup"])

    def browser(self) -> str | None:
        return WebEngine(self.settings).browser()

    def node(self) -> str | None:
        return WebEngine(self.settings).node()

    def _installed_targets(self) -> set[str]:
        rustup = self.rustup()
        if rustup and not os.environ.get("RUOJING_RUSTC"):
            try:
                result = subprocess.run([rustup, "target", "list", "--installed"], capture_output=True, text=True,
                                        encoding="utf-8", errors="replace", timeout=8, check=False, env=child_environment(),
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                if result.returncode == 0:
                    return {line.strip() for line in result.stdout.splitlines() if line.strip()}
            except (OSError, subprocess.TimeoutExpired):
                pass
        rustc = self.rustc()
        if not rustc:
            return set()
        try:
            result = subprocess.run([rustc, "--print", "sysroot"], capture_output=True, text=True,
                                    encoding="utf-8", errors="replace", timeout=8, check=False, env=child_environment(),
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            root = Path(result.stdout.strip()) / "lib" / "rustlib"
            return {target for target in (WASM_TARGET, WINDOWS_TARGET) if result.returncode == 0 and (root / target).is_dir()}
        except (OSError, subprocess.TimeoutExpired):
            return set()

    def _status(self) -> tuple[dict[str, dict], bool, str]:
        cargo = self.cargo()
        installed = self._installed_targets()
        node = self.node()
        browser = self.browser()
        windows_host = sys.platform == "win32" and platform.machine().lower() in {"amd64", "x86_64"}
        statuses = {}
        for target in ("web", "windows"):
            build_ready = bool(cargo and (target == "web" and WASM_TARGET in installed or
                                         target == "windows" and windows_host and WINDOWS_TARGET in installed))
            run_ready = build_ready and bool(node and browser) if target == "web" else build_ready
            missing = []
            if not cargo:
                missing.append("Cargo")
            if target == "web" and WASM_TARGET not in installed:
                missing.append("wasm32 target（rustup target add wasm32-unknown-unknown）")
            if target == "windows" and not windows_host:
                missing.append("Windows x86_64 主机")
            if target == "windows" and windows_host and WINDOWS_TARGET not in installed:
                missing.append("Windows Rust target")
            detail = "已解析本地工具链，无需远端连接" if build_ready else "未配置完整：" + "、".join(missing)
            statuses[target] = {
                "supported": True,
                "configured": build_ready,
                "connection": "not_required",
                "available": run_ready,
                "detail": detail,
                "actions": {"validate": build_ready and bool(node) if target == "web" else build_ready,
                            "run": run_ready, "export": build_ready},
            }
        if not node:
            statuses["web"]["detail"] += "；Web 校验/运行缺少 Node"
        if not browser:
            statuses["web"]["detail"] += "；真实页面运行缺少 Edge/Chrome"
        available = all(item["available"] for item in statuses.values())
        detail = "；".join(f"{target.upper()}：{item['detail']}" for target, item in statuses.items())
        return statuses, available, detail

    def availability(self) -> tuple[bool, str]:
        _, available, detail = self._status()
        return available, detail

    def public(self) -> dict:
        targets, available, detail = self._status()
        return dict(id=self.id, name=self.name, dimensions=list(self.dimensions), available=available,
                    detail=detail, targets=targets)

    def scaffold(self, game_dir: Path, project: dict) -> None:
        name = project["name"].replace("\r", " ").replace("\n", " ").replace("\u2028", " ").replace("\u2029", " ")
        files = {
            "Cargo.toml": CARGO_TOML, "Cargo.lock": CARGO_LOCK, "src/lib.rs": RUST_CORE, "src/main.rs": RUST_HOST,
            "src/windows.rs": (Path(__file__).with_name("templates") / "aot/windows.rs").read_text("utf-8"),
            ".cargo/config.toml": '[target.x86_64-pc-windows-msvc]\nrustflags = ["-C", "target-feature=+crt-static"]\n',
            "web/index.html": WEB_INDEX.format(name=html.escape(name)), "web/main.js": WEB_MAIN,
            "web/style.css": WEB_STYLE, "web/smoke.mjs": WEB_SMOKE,
            ".gitignore": "build/\n",
        }
        for relative, content in files.items():
            write_if_missing(game_dir / relative, content)
        (game_dir / "assets").mkdir(exist_ok=True)

    def preview_path(self, game_dir: Path) -> str | None:
        return "build/web/index.html" if (game_dir / "build/web/index.html").is_file() else None

    def _require_target(self, target: str, action: str) -> str:
        if target not in TARGETS:
            return f"AOT 首期仅支持 web、windows，不支持 {target!r}；不会静默改用其他平台。"
        status = self._status()[0][target]
        if not status["actions"].get(action):
            return f"{target} 的 {action} 未就绪：{status['detail']}"
        return ""

    @staticmethod
    def _usage(started: float, processes: int = 1) -> dict:
        return {"elapsed_ms": round((time.monotonic() - started) * 1000), "processes": processes}

    @staticmethod
    def _combined_usage(*results: BuildResult) -> dict:
        return {"elapsed_ms": sum(int(item.usage.get("elapsed_ms", 0)) for item in results),
                "processes": sum(int(item.usage.get("processes", 0)) for item in results)}

    def _environment(self, game_dir: Path) -> dict:
        target = game_dir / "build" / "cargo"
        target.mkdir(parents=True, exist_ok=True)
        env = {"CARGO_TARGET_DIR": str(target), "CARGO_TERM_COLOR": "never"}
        rustc = self.rustc()
        if rustc:
            env["RUSTC"] = rustc
        return env

    def _missing_sources(self, game_dir: Path) -> list[str]:
        return [relative for relative in SOURCES if not (game_dir / relative).is_file()]

    async def _cargo(self, game_dir: Path, target: str, check: bool = False) -> tuple[int, str]:
        args = [self.cargo(), "check" if check else "build", "--manifest-path", str(game_dir / "Cargo.toml"),
                "--locked", "--release", "--target", WASM_TARGET if target == "web" else WINDOWS_TARGET]
        # Validate the same profile as export: the no_std WASM library requires panic=abort.
        # Never compile the std-based native host into the WASM target.
        args.extend(["--lib"] if target == "web" else ["--bin", "ruojing_aot_host"])
        return await run_process(args, cwd=game_dir, timeout=600, env=self._environment(game_dir))

    async def validate(self, game_dir: Path) -> BuildResult:
        started = time.monotonic()
        missing = self._missing_sources(game_dir)
        if missing:
            return BuildResult(False, "validate", "AOT 工程缺少：" + "、".join(missing), target="all",
                               error_code="AOT_INVALID_PROJECT", usage=self._usage(started, 0))
        problems, logs, processes = [], [], 0
        static = await WebEngine(self.settings).validate(game_dir / "web")
        if not static.ok:
            problems.append(static.log)
        logs.append(static.log)
        for target in ("web", "windows"):
            requirement = self._require_target(target, "validate")
            if requirement:
                problems.append(requirement)
                continue
            code, log = await self._cargo(game_dir, target, check=True)
            processes += 1
            logs.append(f"[{target} cargo check]\n{log}")
            if code != 0:
                problems.append(f"{target} Rust 校验失败（退出码 {code}）")
        return BuildResult(not problems, "validate", ("\n\n".join(problems + logs) if problems else "\n\n".join(logs))[-12000:],
                           target="all", error_code="AOT_VALIDATION_FAILED" if problems else None,
                           usage=self._usage(started, processes))

    async def export(self, game_dir: Path, target: str | None = None) -> BuildResult:
        started = time.monotonic()
        target = target or "web"
        requirement = self._require_target(target, "export")
        if requirement:
            code = "AOT_UNSUPPORTED_TARGET" if target not in TARGETS else "AOT_TOOLCHAIN_UNAVAILABLE"
            return BuildResult(False, "export", requirement, target=target, error_code=code, usage=self._usage(started, 0))
        missing = self._missing_sources(game_dir)
        if missing:
            return BuildResult(False, "export", "AOT 工程缺少：" + "、".join(missing), target=target,
                               error_code="AOT_INVALID_PROJECT", usage=self._usage(started, 0))
        code, log = await self._cargo(game_dir, target)
        if code != 0:
            return BuildResult(False, "export", f"{target} AOT 编译失败（退出码 {code}）。\n{log[-9000:]}", target=target,
                               error_code="AOT_BUILD_FAILED", usage=self._usage(started))
        if target == "web":
            source = game_dir / "build/cargo" / WASM_TARGET / "release/ruojing_aot_game.wasm"
            output = game_dir / "build/web"
            output.mkdir(parents=True, exist_ok=True)
            if not source.is_file():
                return BuildResult(False, "export", "Cargo 成功但未生成 WebAssembly 产物。", target=target,
                                   error_code="AOT_ARTIFACT_MISSING", usage=self._usage(started))
            for name in ("index.html", "main.js", "style.css"):
                shutil.copyfile(game_dir / "web" / name, output / name)
            shutil.copyfile(source, output / "game.wasm")
            artifacts = ["build/web/index.html", "build/web/game.wasm"]
        else:
            source = game_dir / "build/cargo" / WINDOWS_TARGET / "release/ruojing_aot_host.exe"
            output = game_dir / "build/windows"
            output.mkdir(parents=True, exist_ok=True)
            if not source.is_file():
                return BuildResult(False, "export", "Cargo 成功但未生成 Windows exe。", target=target,
                                   error_code="AOT_ARTIFACT_MISSING", usage=self._usage(started))
            shutil.copyfile(source, output / "game.exe")
            artifacts = ["build/windows/game.exe"]
        return BuildResult(True, "export", f"{target} AOT 编译与产物核验通过。\n{log[-4000:]}", artifacts,
                           target=target, usage=self._usage(started))

    async def run(self, game_dir: Path, seconds: float = 8) -> BuildResult:
        del seconds  # The deterministic native/WASM probes finish immediately; browser smoke is timed by Services.
        started = time.monotonic()
        for target in ("web", "windows"):
            requirement = self._require_target(target, "run")
            if requirement:
                return BuildResult(False, "run", requirement, target=target,
                                   error_code="AOT_TOOLCHAIN_UNAVAILABLE", usage=self._usage(started, 0))
        web = await self.export(game_dir, "web")
        if not web.ok:
            return BuildResult(False, "run", "Web 构建未通过，未宣称运行成功。\n" + web.log, target="web",
                               error_code=web.error_code, usage=web.usage)
        windows = await self.export(game_dir, "windows")
        if not windows.ok:
            return BuildResult(False, "run", "Windows 构建未通过，未宣称双平台运行成功。\n" + windows.log, target="windows",
                               artifacts=web.artifacts + windows.artifacts,
                               error_code=windows.error_code, usage=self._combined_usage(web, windows))
        artifacts = web.artifacts + windows.artifacts
        native_code, native_log = await run_process([str(game_dir / "build/windows/game.exe"), "--smoke"], cwd=game_dir,
                                                    timeout=30, env=self._environment(game_dir))
        web_code, web_log = await run_process([self.node(), str(game_dir / "web/smoke.mjs"),
                                               str(game_dir / "build/web/game.wasm")], cwd=game_dir, timeout=30)
        results = (web, windows)
        usage = self._combined_usage(*results)
        usage["processes"] += 2
        usage["elapsed_ms"] = round((time.monotonic() - started) * 1000)
        if native_code != 0 or web_code != 0:
            return BuildResult(False, "run", f"原生/WebAssembly 进程失败：windows={native_code}, web={web_code}\n"
                               f"[windows]\n{native_log[-3500:]}\n[web-wasm]\n{web_log[-3500:]}", target="all",
                               artifacts=artifacts, error_code="AOT_RUNTIME_FAILED", usage=usage)
        try:
            native = _snapshot(native_log, "windows")
            browser = _snapshot(web_log, "web")
        except (ValueError, json.JSONDecodeError) as error:
            return BuildResult(False, "run", f"无法读取 AOT 运行凭据：{error}\n{native_log[-2000:]}\n{web_log[-2000:]}",
                               target="all", artifacts=artifacts, error_code="AOT_RUNTIME_EVIDENCE_MISSING", usage=usage)
        fields = ("hash", "score", "ticks", "player_x", "player_y")
        if any(native[field] != browser[field] for field in fields) or native["score"] < 1 or native["ticks"] != 240:
            return BuildResult(False, "run", "Windows 与 WebAssembly 的共享核心状态不一致：\n"
                               + json.dumps({"windows": native, "web": browser}, ensure_ascii=False), target="all",
                               artifacts=artifacts, error_code="AOT_RUNTIME_MISMATCH", usage=usage)
        screenshot = game_dir / "build/windows/window-smoke.bmp"
        screenshot.unlink(missing_ok=True)
        window_code, window_log = await run_process(
            [str(game_dir / "build/windows/game.exe"), "--window-smoke", str(screenshot)], cwd=game_dir, timeout=30)
        usage["processes"] += 1
        usage["elapsed_ms"] = round((time.monotonic() - started) * 1000)
        try:
            window = _snapshot(window_log.replace("RUOJING_AOT_WINDOW ", "RUOJING_AOT "), "windows")
            if (window_code != 0 or not screenshot.is_file() or screenshot.stat().st_size <= 54
                    or type(window.get("paints")) is not int or window["paints"] < 1
                    or not isinstance(window.get("checks"), list)
                    or not all(check in window["checks"] for check in WINDOW_SMOKE_CHECKS)
                    or any(window[field] != native[field] for field in fields)):
                raise ValueError("原生窗口检查、截图或核心状态不完整")
        except (ValueError, json.JSONDecodeError) as error:
            return BuildResult(False, "run", f"Windows 窗口验收失败：{error}。旧控制台工程需更新 src/main.rs 与 src/windows.rs。\n{window_log[-4000:]}",
                               target="windows", artifacts=artifacts, error_code="AOT_NATIVE_WINDOW_FAILED", usage=usage)
        artifacts.append("build/windows/window-smoke.bmp")
        return BuildResult(True, "run", "Windows 原生与 WebAssembly 已执行同一 Rust 核心，确定性状态一致：\n"
                           + json.dumps({"windows": native, "web": browser}, ensure_ascii=False)
                           + "\nWindows 原生窗口绘制、移动、计分、碰撞、暂停、重开与失焦释放检查通过。\n"
                           + json.dumps(window, ensure_ascii=False),
                           target="all", artifacts=artifacts, usage=usage)

    async def smoke(self, url: str, seconds: float = 8) -> BuildResult:
        result = await WebEngine(self.settings).smoke(url, seconds, ready_marker="aot-ready")
        result.target = "web"
        if not result.ok:
            result.error_code = "AOT_BROWSER_SMOKE_FAILED"
        return result

    def lookup_api(self, query: str) -> str:
        return ("AOT 首期桥接 API：rj_reset / rj_tick / rj_state_hash / rj_player_x / rj_player_y / "
                "rj_target_x / rj_target_y / rj_score / rj_ticks。请直接阅读 src/lib.rs；"
                f"当前查询：{query}。玩法只写入共享 Rust 核心，不得在 JS 或 Windows host 复制。")


def _snapshot(log: str, platform_name: str) -> dict:
    line = next((line for line in log.splitlines() if line.startswith("RUOJING_AOT ")), None)
    if line is None:
        raise ValueError(f"{platform_name} 缺少 RUOJING_AOT 状态行")
    value = json.loads(line[len("RUOJING_AOT "):])
    if not isinstance(value, dict):
        raise ValueError(f"{platform_name} 状态必须是 JSON 对象")
    if value.get("platform") != platform_name:
        raise ValueError(f"运行平台凭据不符：{value.get('platform')!r}")
    for field in ("hash", "score", "ticks", "player_x", "player_y"):
        if type(value.get(field)) is not int:
            raise ValueError(f"{platform_name} 的 {field} 不是整数")
    return value

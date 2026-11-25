//! 若境桌面壳：启动 Python 核心服务，就绪后在系统 WebView2 中打开工作台。
mod core;
mod policy;
mod updates;
mod update_sources;

use std::path::{Path, PathBuf};
use std::thread;
use std::time::{Duration, Instant};

use tauri::webview::NewWindowResponse;
use tauri::{AppHandle, Manager, RunEvent, Url, WebviewUrl, WebviewWindowBuilder};
use tauri_plugin_dialog::{DialogExt, MessageDialogKind};

use crate::core::{Core, Launch, Layout};

const STDERR_TAIL: usize = 60;
/// 启动星空动画至少展示这么久，core 秒开时也不会一闪而过。
const SPLASH_MIN: Duration = Duration::from_millis(1600);
/// 与 splash/index.html 的离场跃迁时长一致。
const SPLASH_LEAVE: Duration = Duration::from_millis(900);

/// 本次启动的连接信息与 core 子进程。
struct Shell {
    core: Core,
    /// 可以拿到凭据、调用命令的应用源（core，开发时还有 Vite）。
    sources: Vec<String>,
}

struct Plan {
    base: String,
    port: u16,
    token: String,
    dev_url: Option<String>,
    /// None 表示使用外部已运行的 core（RUOJING_CORE_URL）。
    layout: Option<Layout>,
}

fn env(name: &str) -> Option<String> {
    std::env::var(name).ok().filter(|v| !v.trim().is_empty())
}

fn random_token() -> Result<String, String> {
    let mut bytes = [0u8; 32];
    getrandom::fill(&mut bytes).map_err(|e| format!("无法生成凭据：{e}"))?;
    Ok(bytes.iter().map(|b| format!("{b:02x}")).collect())
}

/// Electron 版的 userData 目录（%APPDATA%\若境），沿用以保留老用户的项目与设置。
fn data_home(app: &AppHandle) -> PathBuf {
    match std::env::var_os("APPDATA") {
        Some(appdata) if cfg!(windows) => PathBuf::from(appdata).join("若境"),
        _ => app.path().app_data_dir().unwrap_or_else(|_| PathBuf::from("storage")),
    }
}

fn layout(app: &AppHandle) -> Result<Layout, String> {
    let home = data_home(app);
    if cfg!(debug_assertions) {
        // 开发时直接使用源码目录，改动 core 后重启壳即可生效。
        let desktop = Path::new(env!("CARGO_MANIFEST_DIR")).join("..");
        return Ok(Layout {
            core: desktop.join("../core"),
            web_dist: desktop.join("../web/dist"),
            bundled_python: desktop.join("python-runtime/python.exe"),
            blender_plugin: desktop.join("../integrations/dsh-blender-plugin"),
            bundled_node: desktop.join(".stage/node/node.exe"),
            home,
        });
    }
    let resources = core::process_path(&app.path().resource_dir().map_err(|e| format!("无法定位安装目录：{e}"))?);
    Ok(Layout {
        core: resources.join("core"),
        web_dist: resources.join("web").join("dist"),
        bundled_python: resources.join("python").join("python.exe"),
        blender_plugin: resources.join("dsh-blender-plugin"),
        bundled_node: resources.join("node").join("node.exe"),
        home,
    })
}

fn plan(app: &AppHandle) -> Result<Plan, String> {
    let dev_url = env("RUOJING_DEV_URL").map(|u| policy::local_url(&u)).transpose()?;
    // 使用已运行的 core（例如开发时的 uvicorn --reload），不再自行启动。
    if let Some(external) = env("RUOJING_CORE_URL") {
        let base = policy::local_url(external.trim_end_matches('/'))?;
        let port = Url::parse(&base).ok().and_then(|u| u.port_or_known_default()).unwrap_or(80);
        return Ok(Plan { base, port, token: env("RUOJING_AUTH_TOKEN").unwrap_or_default(), dev_url, layout: None });
    }
    // 开发时 Vite 代理默认指向 8765。
    let port = match env("RUOJING_PORT").and_then(|p| p.parse().ok()) {
        Some(port) => port,
        None if dev_url.is_some() => 8765,
        None => core::free_port().map_err(|e| format!("无法分配本机端口：{e}"))?,
    };
    Ok(Plan {
        base: format!("http://127.0.0.1:{port}"),
        port,
        token: random_token()?,
        dev_url,
        layout: Some(layout(app)?),
    })
}

/// 在页面脚本之前注入 window.ruojing（与原 preload.js 相同的接口），只给应用文档本身。
fn bridge_script(core_url: &str, token: &str, sources: &[String]) -> String {
    let json = |v: &str| format!("\"{}\"", v.replace('\\', "\\\\").replace('"', "\\\""));
    let sources = sources.iter().map(|s| json(s)).collect::<Vec<_>>().join(",");
    format!(
        r#"(function () {{
  if (window.top !== window || [{sources}].indexOf(location.origin) < 0
      || ['/', '/index.html'].indexOf(location.pathname) < 0) return;
  var invoke = function (cmd, args) {{ return window.__TAURI_INTERNALS__.invoke(cmd, args); }};
  Object.defineProperty(window, 'ruojing', {{ value: Object.freeze({{
    coreUrl: {core_url},
    authToken: {token},
    platform: 'win32',
    openPath: function (p) {{ return invoke('open_path', {{ path: String(p) }}); }},
    openUrl: function (u) {{ return invoke('open_external_url', {{ url: String(u) }}); }},
    selectDirectory: function (d) {{ return invoke('select_directory', {{ defaultPath: String(d || '') }}); }},
    selectModelFile: function () {{ return invoke('select_model_file'); }},
    updates: Object.freeze({{
      status: function () {{ return invoke('update_status'); }},
      check: function () {{ return invoke('update_check'); }},
      download: function () {{ return invoke('update_download'); }},
      install: function () {{ return invoke('update_install'); }},
      setSource: function (source) {{ return invoke('update_source', {{ source: source == null ? null : String(source) }}); }}
    }})
  }}) }});
}})();"#,
        core_url = json(core_url),
        token = json(token),
    )
}

/// 打开外链。失败必须返回原因交给调用方记录，不能再像以前一样静默吞掉。
fn open_external(url: &Url) -> Result<(), String> {
    if !matches!(url.scheme(), "http" | "https") {
        return Err(format!("拒绝打开非 HTTP(S) 地址：{url}"));
    }
    if let Err(error) = tauri_plugin_opener::open_url(url.as_str(), None::<&str>) {
        // 默认浏览器关联损坏时 opener 会失败；explorer 走同一套关联，但失败面更小。
        #[cfg(windows)]
        {
            return match std::process::Command::new("explorer").arg(url.as_str()).spawn() {
                Ok(_) => Ok(()),
                Err(fallback) => Err(format!("无法打开 {url}（默认浏览器：{error}；explorer：{fallback}）")),
            };
        }
        #[cfg(not(windows))]
        return Err(format!("无法打开 {url}：{error}"));
    }
    Ok(())
}

fn is_splash(url: &Url) -> bool {
    url.scheme() == "tauri" || url.host_str() == Some("tauri.localhost")
}

fn fail(app: &AppHandle, message: String) {
    let tail = app.state::<Shell>().core.tail(STDERR_TAIL);
    let body = format!("{message}\n\n{}", if tail.is_empty() { "（无输出）" } else { &tail });
    app.dialog().message(body).title("若境核心服务不可用").kind(MessageDialogKind::Error).blocking_show();
    app.state::<Shell>().core.kill();
    app.exit(1);
}

fn trusted(webview: &tauri::Webview, shell: &Shell) -> Result<(), String> {
    let ok = webview.label() == "main" && webview.url().is_ok_and(|u| policy::is_app_url(&u, &shell.sources));
    if ok { Ok(()) } else { Err("不允许的调用来源".into()) }
}

/// 用资源管理器打开目录；成功返回空串，失败返回原因（与 Electron shell.openPath 一致）。
#[tauri::command]
async fn open_path(webview: tauri::Webview, shell: tauri::State<'_, Shell>, path: String) -> Result<String, String> {
    trusted(&webview, &shell)?;
    let dir = PathBuf::from(&path);
    // 只打开目录：不能借此执行任意文件。
    if !dir.is_absolute() || !dir.is_dir() {
        return Ok(format!("目录不存在：{path}"));
    }
    Ok(tauri_plugin_opener::open_path(&dir, None::<&str>).err().map(|e| e.to_string()).unwrap_or_default())
}

#[tauri::command]
async fn select_directory(
    window: tauri::WebviewWindow,
    webview: tauri::Webview,
    shell: tauri::State<'_, Shell>,
    default_path: String,
) -> Result<Option<String>, String> {
    trusted(&webview, &shell)?;
    let mut dialog = webview.dialog().file().set_title("选择项目文件夹").set_parent(&window);
    if Path::new(&default_path).is_absolute() {
        dialog = dialog.set_directory(&default_path);
    }
    Ok(dialog.blocking_pick_folder().and_then(|p| p.into_path().ok()).map(|p| p.display().to_string()))
}

#[tauri::command]
async fn select_model_file(
    window: tauri::WebviewWindow,
    webview: tauri::Webview,
    shell: tauri::State<'_, Shell>,
) -> Result<Option<String>, String> {
    trusted(&webview, &shell)?;
    Ok(webview.dialog().file().set_title("导入角色模型（最大 200 MB）").set_parent(&window)
        .add_filter("角色模型", &["glb", "vrm"]).blocking_pick_file()
        .and_then(|p| p.into_path().ok()).map(|p| p.display().to_string()))
}

/// 前端点击资源链接时直接唤起系统浏览器，不再依赖 WebView2 的新窗口事件。
#[tauri::command]
async fn open_external_url(webview: tauri::Webview, shell: tauri::State<'_, Shell>, url: String) -> Result<(), String> {
    trusted(&webview, &shell)?;
    let parsed = Url::parse(&url).map_err(|e| format!("无效地址：{e}"))?;
    open_external(&parsed)
}

fn setup(app: &mut tauri::App) -> Result<(), Box<dyn std::error::Error>> {
    let handle = app.handle().clone();
    updates::setup(&handle);
    let plan = match plan(&handle) {
        Ok(plan) => plan,
        Err(message) => {
            app.manage(Shell { core: Core::default(), sources: vec![] });
            thread::spawn(move || fail(&handle, message));
            return Ok(());
        }
    };
    let sources: Vec<String> = [Some(plan.base.clone()), plan.dev_url.clone()].into_iter().flatten().collect();
    app.manage(Shell { core: Core::default(), sources: sources.clone() });

    // 端口在运行时才确定，命令权限只授予这些确切的源；同为 127.0.0.1 的游戏预览服务端口不同，无权调用。
    let mut capability = tauri::ipc::CapabilityBuilder::new("app-commands")
        .window("main")
        .permission("allow-open-path")
        .permission("allow-open-external-url")
        .permission("allow-select-directory")
        .permission("allow-select-model-file")
        .permission("allow-update-status")
        .permission("allow-update-source")
        .permission("allow-update-check")
        .permission("allow-update-download")
        .permission("allow-update-install");
    for source in &sources {
        capability = capability.remote(format!("{source}/*"));
    }
    app.add_capability(capability)?;

    let nav_sources = sources.clone();
    let nav_shell = app.handle().clone();
    let new_window_shell = app.handle().clone();
    let window = WebviewWindowBuilder::new(app, "main", WebviewUrl::App("index.html".into()))
        .title("若境")
        .inner_size(1440.0, 900.0)
        .min_inner_size(1000.0, 640.0)
        // 与工作台浅色主题一致，页面切换时不闪黑。
        .background_color(tauri::window::Color(0xf8, 0xf7, 0xfd, 0xff))
        .initialization_script(bridge_script(&plan.base, &plan.token, &sources))
        // 应用窗口不离开应用本身，外链交给系统浏览器。
        .on_navigation(move |url| {
            let allowed = is_splash(url) || policy::is_app_url(url, &nav_sources);
            if !allowed {
                if let Err(error) = open_external(&url) {
                    nav_shell.state::<Shell>().core.push_log(format!("[desktop] {error}"));
                }
            }
            allowed
        })
        // 新窗口 / target=_blank 链接在默认浏览器中打开。
        .on_new_window(move |url, _features| {
            if let Err(error) = open_external(&url) {
                new_window_shell.state::<Shell>().core.push_log(format!("[desktop] {error}"));
            }
            NewWindowResponse::Deny
        })
        .build()?;
    // 经 SmartScreen“仍要运行”等由其他进程代为启动时，本进程没有前台权限，窗口会落在其他窗口后面，
    // 启动动画在背后放完。置顶再取消可把窗口提到普通窗口的最上层（不受前台锁限制），之后照常可被遮挡。
    let _ = window.set_always_on_top(true);
    let _ = window.set_always_on_top(false);
    let _ = window.set_focus();

    let shown = Instant::now();
    thread::spawn(move || {
        let shell = handle.state::<Shell>();
        let launch = Launch {
            port: plan.port,
            token: &plan.token,
            base: &plan.base,
            creator_origins: &sources.join(","),
        };
        let started = match &plan.layout {
            Some(layout) => shell.core.start(layout, &launch).and_then(|_| core::wait_for_health(plan.port, Some(&shell.core))),
            None => core::wait_for_health(plan.port, None),
        };
        if let Err(message) = started {
            return fail(&handle, message);
        }
        match &plan.layout {
            Some(layout) => shell.core.start_blender(layout),
            None => match layout(&handle) {
                Ok(layout) => shell.core.start_blender(&layout),
                Err(error) => shell.core.push_log(format!("[desktop] 无法定位 Blender 后端：{error}")),
            },
        }
        thread::sleep(SPLASH_MIN.saturating_sub(shown.elapsed()));
        // 先在启动页播放跃迁离场，淡回浅色底后再切到工作台。
        if window.eval("window.ruojingSplashLeave && window.ruojingSplashLeave()").is_ok() {
            thread::sleep(SPLASH_LEAVE);
        }
        let target = plan.dev_url.as_deref().unwrap_or(&plan.base);
        match Url::parse(&format!("{target}/")) {
            Ok(url) => {
                if let Err(e) = window.navigate(url) {
                    return fail(&handle, format!("无法打开工作台：{e}"));
                }
            }
            Err(e) => return fail(&handle, format!("无效的地址 {target}：{e}")),
        }
        if let Some(layout) = &plan.layout {
            if let Err(reason) = shell.core.supervise(layout, &launch) {
                fail(&handle, reason);
            }
        }
    });
    Ok(())
}

pub fn run() {
    let app = tauri::Builder::default()
        // 单实例插件须最先注册：再次启动时把已有窗口提到前台。
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.unminimize();
                let _ = window.show();
                let _ = window.set_always_on_top(true);
                let _ = window.set_always_on_top(false);
                let _ = window.set_focus();
            }
        }))
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .invoke_handler(tauri::generate_handler![open_path, select_directory, select_model_file, open_external_url,
            updates::update_status, updates::update_source, updates::update_check,
            updates::update_download, updates::update_install])
        .setup(setup)
        .build(tauri::generate_context!())
        .expect("若境启动失败");
    app.run(|app, event| {
        if let RunEvent::Exit = event {
            if let Some(shell) = app.try_state::<Shell>() {
                shell.core.kill();
            }
        }
    });
}

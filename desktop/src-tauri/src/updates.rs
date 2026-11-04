//! 应用更新由桌面壳持有：切换页面不会中断下载，前端不能提供安装路径或安装内容。
use std::{fs, path::PathBuf, sync::Mutex, time::Duration};

use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Manager, State, Webview};
use tauri_plugin_updater::{Update, UpdaterExt};

use crate::{data_home, trusted, update_sources, Shell};
const PUBLIC_KEY: &str = match option_env!("RUOJING_UPDATE_PUBLIC_KEY") {
    Some(value) => value,
    None => "",
};

#[derive(Clone, Debug, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Phase { Idle, Checking, Current, Available, Downloading, Ready, Installing, Error }

#[derive(Clone, Serialize)]
pub struct Release {
    version: String,
    notes: String,
    published_at: Option<String>,
}

#[derive(Clone, Serialize)]
pub struct Status {
    current_version: String,
    endpoint: String,
    default_endpoint: String,
    signature_configured: bool,
    install_supported: bool,
    phase: Phase,
    latest: Option<Release>,
    downloaded: u64,
    total: Option<u64>,
    error: Option<String>,
}

struct Inner {
    status: Status,
    update: Option<Update>,
    bytes: Option<Vec<u8>>,
}

impl Inner {
    fn clear(&mut self, phase: Phase) {
        self.update = None;
        self.bytes = None;
        self.status.latest = None;
        self.status.downloaded = 0;
        self.status.total = None;
        self.status.error = None;
        self.status.phase = phase;
    }
}

pub struct Updates {
    inner: Mutex<Inner>,
    // try_lock 防止重复点击、多个窗口或刷新后重复发起下载/安装。
    operation: tauri::async_runtime::Mutex<()>,
    source_path: PathBuf,
}

#[derive(Serialize, Deserialize)]
struct Source { endpoint: String }

fn endpoint(value: &str) -> Result<String, String> {
    let value = value.trim();
    if value.is_empty() { return Ok(String::new()); }
    let url = url::Url::parse(value).map_err(|_| "请输入有效的 HTTPS 更新清单地址")?;
    if url.scheme() != "https" || url.host_str().is_none()
        || !url.username().is_empty() || url.password().is_some() || url.fragment().is_some()
    {
        return Err("更新清单必须使用 HTTPS 地址，且不包含账号、密码或锚点".into());
    }
    Ok(url.to_string())
}

impl Updates {
    fn new(version: String, source_path: PathBuf, default: &str) -> Self {
        let loaded = match fs::read(&source_path) {
            Ok(bytes) => serde_json::from_slice::<Source>(&bytes)
                .map_err(|e| format!("无法读取更新源配置：{e}"))
                .and_then(|s| endpoint(&s.endpoint)),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => endpoint(default),
            Err(e) => Err(format!("无法读取更新源配置：{e}")),
        };
        let (source, error) = match loaded {
            Ok(source) => (source, None),
            Err(error) => (String::new(), Some(error)),
        };
        Self {
            inner: Mutex::new(Inner {
                status: Status {
                    current_version: version, endpoint: source, default_endpoint: default.trim().into(),
                    signature_configured: !PUBLIC_KEY.trim().is_empty(),
                    install_supported: cfg!(windows) && !cfg!(debug_assertions),
                    phase: if error.is_some() { Phase::Error } else { Phase::Idle },
                    latest: None, downloaded: 0, total: None, error,
                },
                update: None, bytes: None,
            }),
            operation: tauri::async_runtime::Mutex::new(()), source_path,
        }
    }

    fn snapshot(&self) -> Status { self.inner.lock().unwrap().status.clone() }

    fn failed(&self, message: String) -> String {
        let mut inner = self.inner.lock().unwrap();
        inner.status.phase = Phase::Error;
        inner.status.error = Some(message.clone());
        message
    }

    fn save_source(&self, value: Option<String>) -> Result<Status, String> {
        let _operation = self.operation.try_lock().map_err(|_| "更新操作进行中，请稍后再修改更新源")?;
        let default = self.snapshot().default_endpoint;
        let source = endpoint(value.as_deref().unwrap_or(&default))?;
        if value.is_none() {
            match fs::remove_file(&self.source_path) {
                Ok(()) => {},
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => {},
                Err(e) => return Err(format!("恢复默认更新源失败：{e}")),
            }
        } else {
            if let Some(parent) = self.source_path.parent() {
                fs::create_dir_all(parent).map_err(|e| format!("无法保存更新源：{e}"))?;
            }
            let temporary = self.source_path.with_extension("json.tmp");
            let bytes = serde_json::to_vec(&Source { endpoint: source.clone() }).map_err(|e| e.to_string())?;
            fs::write(&temporary, bytes).map_err(|e| format!("无法保存更新源：{e}"))?;
            fs::rename(&temporary, &self.source_path).map_err(|e| format!("无法保存更新源：{e}"))?;
        }
        let mut inner = self.inner.lock().unwrap();
        inner.clear(Phase::Idle);
        inner.status.endpoint = source;
        Ok(inner.status.clone())
    }
}

pub fn setup(app: &AppHandle) {
    app.manage(Updates::new(app.package_info().version.to_string(), data_home(app).join("update-source.json"), update_sources::default_source()));
}

#[tauri::command]
pub fn update_status(webview: Webview, shell: State<'_, Shell>, updates: State<'_, Updates>) -> Result<Status, String> {
    trusted(&webview, &shell)?;
    Ok(updates.snapshot())
}

#[tauri::command]
pub fn update_source(webview: Webview, shell: State<'_, Shell>, updates: State<'_, Updates>, source: Option<String>) -> Result<Status, String> {
    trusted(&webview, &shell)?;
    updates.save_source(source)
}

#[tauri::command]
pub async fn update_check(app: AppHandle, webview: Webview, shell: State<'_, Shell>, updates: State<'_, Updates>) -> Result<Status, String> {
    trusted(&webview, &shell)?;
    let _operation = updates.operation.try_lock().map_err(|_| "已有更新操作正在进行")?;
    let status = updates.snapshot();
    if status.endpoint.is_empty() { return Err("请先配置更新清单地址".into()); }
    if !status.signature_configured { return Err("此构建尚未配置更新签名公钥，请联系发布者启用在线更新".into()); }
    updates.inner.lock().unwrap().clear(Phase::Checking);
    let result = async {
        let source = url::Url::parse(&endpoint(&status.endpoint)?).map_err(|e| e.to_string())?;
        let source = update_sources::resolve(source).await?;
        let cleanup = app.clone();
        let updater = app.updater_builder()
            .pubkey(PUBLIC_KEY.trim())
            .endpoints(vec![source]).map_err(|e| e.to_string())?
            .timeout(Duration::from_secs(30))
            .on_before_exit(move || {
                // Windows 更新器直接退出进程，不经过 RunEvent::Exit，先释放内置运行时文件。
                if let Some(shell) = cleanup.try_state::<Shell>() { shell.core.kill(); }
                cleanup.cleanup_before_exit();
            })
            .build().map_err(|e| e.to_string())?;
        let mut update = updater.check().await.map_err(|e| format!("检查更新失败：{e}"))?;
        if let Some(update) = update.as_mut() {
            endpoint(update.download_url.as_str())?;
            update.timeout = Some(Duration::from_secs(30 * 60));
        }
        Ok::<_, String>(update)
    }.await;
    match result {
        Ok(update) => {
            let mut inner = updates.inner.lock().unwrap();
            inner.status.latest = update.as_ref().map(|u| Release {
                version: u.version.clone(), notes: u.body.clone().unwrap_or_default(),
                published_at: u.raw_json.get("pub_date").and_then(|v| v.as_str()).map(str::to_owned),
            });
            inner.status.phase = if update.is_some() { Phase::Available } else { Phase::Current };
            inner.update = update;
            Ok(inner.status.clone())
        }
        Err(message) => Err(updates.failed(message)),
    }
}

#[tauri::command]
pub async fn update_download(webview: Webview, shell: State<'_, Shell>, updates: State<'_, Updates>) -> Result<Status, String> {
    trusted(&webview, &shell)?;
    let _operation = updates.operation.try_lock().map_err(|_| "已有更新操作正在进行")?;
    let update = {
        let mut inner = updates.inner.lock().unwrap();
        if inner.bytes.is_some() { return Ok(inner.status.clone()); }
        let update = inner.update.clone().ok_or("请先检查更新，确认有新版本后再下载")?;
        inner.status.phase = Phase::Downloading;
        inner.status.error = None;
        inner.status.downloaded = 0;
        inner.status.total = None;
        update
    };
    match update.download(|length, total| {
        let mut inner = updates.inner.lock().unwrap();
        inner.status.downloaded += length as u64;
        inner.status.total = total;
    }, || {}).await {
        Ok(bytes) => {
            let mut inner = updates.inner.lock().unwrap();
            inner.status.downloaded = bytes.len() as u64;
            inner.status.total = Some(bytes.len() as u64);
            // download 返回前已完成官方插件的签名校验。
            inner.bytes = Some(bytes);
            inner.status.phase = Phase::Ready;
            Ok(inner.status.clone())
        }
        Err(error) => Err(updates.failed(format!("下载或校验更新失败：{error}"))),
    }
}

#[tauri::command]
pub async fn update_install(webview: Webview, shell: State<'_, Shell>, updates: State<'_, Updates>) -> Result<(), String> {
    trusted(&webview, &shell)?;
    let _operation = updates.operation.try_lock().map_err(|_| "已有更新操作正在进行")?;
    let (update, bytes) = {
        let mut inner = updates.inner.lock().unwrap();
        if !inner.status.install_supported { return Err("仅 Windows 正式安装版支持安装更新；开发版请重新构建".into()); }
        if inner.status.phase != Phase::Ready { return Err("请先下载并校验更新包".into()); }
        let update = inner.update.clone().ok_or("更新信息已失效，请重新检查")?;
        let bytes = inner.bytes.take().ok_or("更新包已失效，请重新下载")?;
        inner.status.phase = Phase::Installing;
        (update, bytes)
    };
    // Windows 上插件负责启动 NSIS、退出和安装后重新启动，不在当前进程执行二次 restart。
    let result = tauri::async_runtime::spawn_blocking(move || update.install(bytes)).await;
    match result {
        Ok(Ok(())) => Ok(()),
        Ok(Err(error)) => Err(updates.failed(format!("启动安装失败，请重新下载后重试；若工作台断开，请重新打开若境：{error}"))),
        Err(error) => Err(updates.failed(format!("安装任务失败：{error}"))),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ordinary_build_has_a_deserializable_updater_config_without_release_credentials() {
        let config: serde_json::Value = serde_json::from_str(include_str!("../tauri.conf.json")).unwrap();
        let updater: tauri_plugin_updater::Config = serde_json::from_value(config["plugins"]["updater"].clone()).unwrap();
        assert!(updater.pubkey.is_empty());
        assert!(updater.endpoints.is_empty());
    }

    #[test]
    fn source_changes_persist_and_invalidate_previous_downloads() {
        let directory = std::env::temp_dir().join(format!("ruojing-update-source-{}", std::process::id()));
        let path = directory.join("source.json");
        let default = "https://releases.example.com/latest.json";
        let updates = Updates::new("0.4.0".into(), path.clone(), default);
        updates.save_source(None).unwrap();
        assert_eq!(updates.snapshot().phase, Phase::Idle);
        {
            let mut inner = updates.inner.lock().unwrap();
            inner.bytes = Some(vec![1, 2, 3]);
            inner.status.latest = Some(Release { version: "0.4.1".into(), notes: "test fixture".into(), published_at: None });
            inner.status.phase = Phase::Ready;
        }
        let source = "https://mirror.example.com/latest.json";
        let saved = updates.save_source(Some(source.into())).unwrap();
        assert_eq!(saved.phase, Phase::Idle);
        assert!(saved.latest.is_none());
        assert!(updates.inner.lock().unwrap().bytes.is_none());
        assert_eq!(Updates::new("0.4.0".into(), path.clone(), default).snapshot().endpoint, source);
        // 重复保存覆盖已有配置；恢复默认后，新构建的默认地址可以生效。
        updates.save_source(Some(default.into())).unwrap();
        assert_eq!(updates.save_source(None).unwrap().endpoint, default);
        assert!(!path.exists());
        let _ = fs::remove_dir(directory);
    }

    #[test]
    fn active_operations_keep_source_and_progress_unchanged() {
        let updates = Updates::new("0.4.0".into(), PathBuf::new(), "");
        let _operation = updates.operation.try_lock().unwrap();
        assert!(updates.save_source(Some("https://releases.example.com/latest.json".into())).is_err());
        assert!(updates.snapshot().endpoint.is_empty());
    }
}

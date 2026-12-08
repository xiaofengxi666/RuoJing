//! 管理 Python 核心与 Blender 实时后端：启动、探活、收集日志，并在退出时回收自己启动的进程。
use std::collections::VecDeque;
use std::fs::{self, File, OpenOptions};
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;
const LOG_TAIL: usize = 500;
const LOG_ROTATE_BYTES: u64 = 5 * 1024 * 1024;
pub const HEALTH_TIMEOUT: Duration = Duration::from_secs(30);

/// 核心服务需要的目录。
pub struct Layout {
    pub core: PathBuf,
    pub web_dist: PathBuf,
    /// 安装包内置的 Python（scripts/prepare-python.mjs 生成）。
    pub bundled_python: PathBuf,
    /// 项目内置的 dsh-blender-plugin（runtime + addon）。
    pub blender_plugin: PathBuf,
    /// 可选的随安装包分发的 Node.js；开发环境为空时回退到 PATH。
    pub bundled_node: PathBuf,
    pub home: PathBuf,
}

pub struct Launch<'a> {
    pub port: u16,
    pub token: &'a str,
    pub base: &'a str,
    pub creator_origins: &'a str,
}

#[derive(Default)]
pub struct Core {
    stopping: AtomicBool,
    lifecycle: Mutex<()>,
    child: Mutex<Option<Child>>,
    blender_child: Mutex<Option<Child>>,
    #[cfg(windows)]
    job: Mutex<Option<win32job::Job>>,
    #[cfg(windows)]
    blender_job: Mutex<Option<win32job::Job>>,
    log: Arc<Mutex<VecDeque<String>>>,
    log_file: Mutex<Option<Arc<Mutex<File>>>>,
}

pub fn free_port() -> std::io::Result<u16> {
    Ok(TcpListener::bind("127.0.0.1:0")?.local_addr()?.port())
}

fn hidden(cmd: &mut Command) -> &mut Command {
    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW);
    cmd
}

/// 解析 Python 命令：RUOJING_PYTHON → 内置运行时 → 系统 Python。返回 (命令, 前置参数, 是否内置)。
fn find_python(bundled: &Path) -> Option<(PathBuf, Vec<String>, bool)> {
    if let Some(custom) = std::env::var_os("RUOJING_PYTHON").filter(|v| !v.is_empty()) {
        return Some((custom.into(), vec![], false));
    }
    if bundled.is_file() {
        return Some((bundled.to_path_buf(), vec![], true));
    }
    let candidates: &[(&str, &[&str])] = if cfg!(windows) {
        &[("python", &[]), ("py", &["-3"])]
    } else {
        &[("python3", &[]), ("python", &[])]
    };
    candidates.iter().find_map(|(cmd, args)| {
        let ok = hidden(Command::new(cmd).args(*args).arg("--version"))
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status()
            .is_ok_and(|s| s.success());
        ok.then(|| (PathBuf::from(cmd), args.iter().map(|a| a.to_string()).collect(), false))
    })
}

/// 解析 Node.js 命令：RUOJING_NODE → 安装包内置 Node → PATH 中的 node。
fn find_node(bundled: &Path) -> Result<PathBuf, String> {
    if let Some(custom) = std::env::var_os("RUOJING_NODE").filter(|v| !v.is_empty()) {
        let path: PathBuf = custom.into();
        return check_node(&path).map(|_| path);
    }
    if bundled.is_file() {
        return check_node(bundled).map(|_| bundled.to_path_buf());
    }
    let node = PathBuf::from(if cfg!(windows) { "node.exe" } else { "node" });
    check_node(&node).map(|_| node)
}

fn check_node(node: &Path) -> Result<(), String> {
    let output = hidden(Command::new(node).arg("--version"))
        .stdin(Stdio::null()).stderr(Stdio::null()).output()
        .map_err(|e| format!("无法运行 Node.js（{}）：{e}；请设置 RUOJING_NODE 或安装 Node.js 20+", node.display()))?;
    let version = String::from_utf8_lossy(&output.stdout);
    let major = version.trim().trim_start_matches('v').split('.').next().and_then(|v| v.parse::<u32>().ok());
    if output.status.success() && major.is_some_and(|n| n >= 20) {
        Ok(())
    } else {
        Err(format!("Blender 实时后端需要 Node.js 20+，当前 {}：{}", node.display(), version.trim()))
    }
}

pub fn blender_port() -> u16 {
    std::env::var("DSH_BLENDER_HTTP_PORT").ok()
        .and_then(|v| v.trim().parse::<u16>().ok()).filter(|p| *p != 0).unwrap_or(9877)
}

/// Tauri's Windows resource_dir can be a verbatim (\\?\) path. Node's
/// entrypoint resolver rejects that prefix with EISDIR on the drive letter.
pub fn process_path(path: &Path) -> PathBuf {
    #[cfg(windows)]
    {
        use std::os::windows::ffi::{OsStrExt, OsStringExt};
        let wide: Vec<u16> = path.as_os_str().encode_wide().collect();
        let prefix: Vec<u16> = "\\\\?\\".encode_utf16().collect();
        if wide.starts_with(&prefix) {
            let unc: Vec<u16> = "UNC\\".encode_utf16().collect();
            let ordinary = if wide[4..].starts_with(&unc) {
                "\\\\".encode_utf16().chain(wide[8..].iter().copied()).collect::<Vec<_>>()
            } else if wide.get(5) == Some(&(b':' as u16)) {
                wide[4..].to_vec()
            } else {
                return path.to_path_buf();
            };
            return std::ffi::OsString::from_wide(&ordinary).into();
        }
    }
    path.to_path_buf()
}

fn open_log(home: &Path) -> Option<File> {
    let dir = home.join("logs");
    fs::create_dir_all(&dir).ok()?;
    let path = dir.join("core.log");
    let rotate = fs::metadata(&path).is_ok_and(|m| m.len() > LOG_ROTATE_BYTES);
    OpenOptions::new().create(true).append(!rotate).write(true).truncate(rotate).open(path).ok()
}

impl Core {
    pub fn push_log(&self, line: impl Into<String>) {
        push(&self.log, &self.log_file.lock().unwrap(), line.into());
    }

    pub fn tail(&self, lines: usize) -> String {
        let log = self.log.lock().unwrap();
        let skip = log.len().saturating_sub(lines);
        log.iter().skip(skip).cloned().collect::<Vec<_>>().join("\n")
    }

    pub fn start(&self, layout: &Layout, launch: &Launch) -> Result<(), String> {
        let _guard = self.lifecycle.lock().unwrap();
        if self.stopping.load(Ordering::Acquire) {
            return Err("桌面应用正在退出".into());
        }
        let (python, prefix, bundled) = find_python(&layout.bundled_python).ok_or_else(|| {
            if cfg!(debug_assertions) {
                "未找到 Python。请运行 npm run prepare:python 准备内置运行时，或安装 Python 3.11+，或设置环境变量 RUOJING_PYTHON。"
            } else {
                "安装包内置的 Python 运行时缺失，请重新安装若境；也可设置环境变量 RUOJING_PYTHON 指向已安装依赖的 Python 3.11+。"
            }
            .to_string()
        })?;
        if !layout.core.is_dir() {
            return Err(format!("核心目录不存在：{}", layout.core.display()));
        }
        let _ = fs::create_dir_all(&layout.home);

        let file = open_log(&layout.home).map(|f| Arc::new(Mutex::new(f)));
        *self.log_file.lock().unwrap() = file.clone();
        if let Some(f) = &file {
            let stamp = std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map(|d| d.as_secs())
                .unwrap_or(0);
            let _ = writeln!(f.lock().unwrap(), "\n==== core 启动（unix {stamp}，端口 {}）====", launch.port);
        }

        // --app-dir 把 core 加入 sys.path：内置的 embeddable Python 不会自动加入当前目录。
        let mut cmd = Command::new(&python);
        cmd.args(&prefix)
            .args(["-m", "uvicorn", "ruojing.app:app", "--app-dir"])
            .arg(&layout.core)
            .args(["--host", "127.0.0.1", "--port", &launch.port.to_string()])
            .current_dir(&layout.core)
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .env("RUOJING_WEB_DIST", &layout.web_dist)
            .env("RUOJING_HOME", &layout.home)
            .env("RUOJING_AUTH_TOKEN", launch.token)
            .env("RUOJING_BASE_URL", launch.base)
            .env("RUOJING_CREATOR_ORIGINS", launch.creator_origins)
            .env("DSH_BLENDER_HTTP_PORT", blender_port().to_string())
            .env("RUOJING_BLENDER_PLUGIN", &layout.blender_plugin)
            .env("RUOJING_GUI_BREAKAWAY", "1")
            .env("PYTHONUNBUFFERED", "1")
            .env("PYTHONIOENCODING", "utf-8")
            .env("PYTHONUTF8", "1");
        if std::env::var_os("RUOJING_CLOUD_URL").is_none() {
            if let Some(url) = option_env!("RUOJING_CLOUD_URL") {
                cmd.env("RUOJING_CLOUD_URL", url);
            }
        }
        if bundled {
            // 不让用户机器上的 Python 环境变量干扰内置运行时。
            cmd.env_remove("PYTHONPATH").env_remove("PYTHONHOME").env("PYTHONNOUSERSITE", "1");
        }
        let mut child = hidden(&mut cmd).spawn().map_err(|e| format!("无法启动 Python（{}）：{e}", python.display()))?;

        // 放入 KILL_ON_JOB_CLOSE 的 Job：壳进程退出（含崩溃）时，core 及其启动的引擎、浏览器一并结束。
        #[cfg(windows)]
        match kill_on_close_job(&child, true) {
            Ok(job) => *self.job.lock().unwrap() = Some(job),
            Err(e) => self.push_log(format!("[desktop] 无法创建进程 Job：{e}，退出时可能残留子进程")),
        }
        if let Some(out) = child.stdout.take() {
            pipe(out, self.log.clone(), file.clone());
        }
        if let Some(err) = child.stderr.take() {
            pipe(err, self.log.clone(), file);
        }
        *self.child.lock().unwrap() = Some(child);
        Ok(())
    }

    /// Blender 是可选能力，启动失败只写日志，工作台仍然可用。
    pub fn start_blender(&self, layout: &Layout) {
        {
            let mut file = self.log_file.lock().unwrap();
            if file.is_none() {
                *file = open_log(&layout.home).map(|f| Arc::new(Mutex::new(f)));
            }
        }
        if std::env::var("RUOJING_DISABLE_BLENDER_BACKEND").ok().as_deref() == Some("1") {
            self.push_log("[desktop] Blender 实时后端自动启动已禁用");
            return;
        }
        if let Err(error) = self.start_blender_on_port(layout, blender_port()) {
            self.push_log(format!("[desktop] Blender 实时后端启动失败：{error}"));
        }
    }

    fn start_blender_on_port(&self, layout: &Layout, port: u16) -> Result<(), String> {
        let mut owned = self.blender_child.lock().unwrap();
        if let Some(child) = owned.as_mut() {
            if child.try_wait().map_err(|e| e.to_string())?.is_none() {
                return Ok(());
            }
            owned.take();
            #[cfg(windows)]
            drop(self.blender_job.lock().unwrap().take());
        }
        if blender_healthy(port) {
            self.push_log(format!("[desktop] 复用已运行的 Blender 实时后端 http://127.0.0.1:{port}"));
            return Ok(());
        }
        let addr = SocketAddr::from(([127, 0, 0, 1], port));
        if TcpStream::connect_timeout(&addr, Duration::from_millis(250)).is_ok() {
            return Err(format!("端口 {port} 已被其他服务占用，或已有 Blender 后端未响应；请检查占用或设置 DSH_BLENDER_HTTP_PORT"));
        }
        let script = layout.blender_plugin.join("start-server.mjs");
        if !script.is_file() {
            return Err(format!("未找到插件启动器：{}", script.display()));
        }
        let node = find_node(&layout.bundled_node)?;
        let work = layout.home.join("blender-rt");
        fs::create_dir_all(&work).map_err(|e| format!("无法创建 Blender 工作目录：{e}"))?;
        let mut cmd = Command::new(&node);
        cmd.arg("start-server.mjs").args(["--port", &port.to_string()])
            .current_dir(process_path(&layout.blender_plugin))
            .env("DSH_BLENDER_HTTP_PORT", port.to_string())
            .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped());
        if std::env::var_os("DSH_BLENDER_WORKDIR").filter(|v| !v.is_empty()).is_none() {
            cmd.env("DSH_BLENDER_WORKDIR", &work);
        }
        let mut child = hidden(&mut cmd).spawn().map_err(|e| format!("无法启动 {}：{e}", node.display()))?;
        #[cfg(windows)]
        match kill_on_close_job(&child, false) {
            Ok(job) => *self.blender_job.lock().unwrap() = Some(job),
            Err(e) => {
                let _ = child.kill();
                let _ = child.wait();
                return Err(format!("无法管理 Blender 后端进程，已停止本次启动：{e}"));
            }
        }
        let file = self.log_file.lock().unwrap().clone();
        if let Some(out) = child.stdout.take() { pipe(out, self.log.clone(), file.clone()); }
        if let Some(err) = child.stderr.take() { pipe(err, self.log.clone(), file); }
        let deadline = Instant::now() + Duration::from_secs(10);
        let result = loop {
            match child.try_wait() {
                Ok(Some(status)) => break Err(format!("后端提前退出（{status}），请查看 core.log")),
                Err(e) => break Err(format!("读取后端进程状态失败：{e}")),
                Ok(None) => {}
            }
            if blender_healthy(port) { break Ok(()); }
            if Instant::now() >= deadline { break Err("等待后端健康检查超时（10s），请查看 core.log".into()); }
            thread::sleep(Duration::from_millis(100));
        };
        if result.is_err() {
            let _ = child.kill();
            let _ = child.wait();
            #[cfg(windows)]
            drop(self.blender_job.lock().unwrap().take());
            return result;
        }
        self.push_log(format!("[desktop] Blender 实时后端已就绪 http://127.0.0.1:{port}（PID {}）", child.id()));
        *owned = Some(child);
        Ok(())
    }

    /// 子进程已退出时返回退出说明。
    pub fn exited(&self) -> Option<String> {
        let mut guard = self.child.lock().unwrap();
        match guard.as_mut().map(|c| c.try_wait()) {
            None => Some("核心进程未运行".into()),
            Some(Ok(Some(status))) => Some(format!("核心进程已退出（{status}）")),
            Some(Err(e)) => Some(format!("核心进程状态未知：{e}")),
            Some(Ok(None)) => None,
        }
    }

    fn stop_python(&self) {
        if let Some(mut child) = self.child.lock().unwrap().take() {
            let _ = child.kill();
            let _ = child.wait();
        }
        // 关闭 Job 句柄会结束仍在运行的孙进程。
        #[cfg(windows)]
        drop(self.job.lock().unwrap().take());
    }

    /// Called only for a Core started by this shell, after initial readiness.
    pub fn supervise(&self, layout: &Layout, launch: &Launch) -> Result<(), String> {
        let mut attempts = VecDeque::new();
        let mut last_error = String::new();
        while !self.stopping.load(Ordering::Acquire) {
            thread::sleep(Duration::from_secs(1));
            if self.stopping.load(Ordering::Acquire) { break; }
            let Some(reason) = self.exited() else { continue };
            let now = Instant::now();
            attempts.retain(|at| now.duration_since(*at) < Duration::from_secs(60));
            if attempts.len() >= 2 {
                return Err(format!("核心服务在一分钟内已重启两次。{reason}\n{last_error}"));
            }
            attempts.push_back(now);
            self.push_log(format!("[desktop] {reason}，正在重启核心服务"));
            self.stop_python();
            let started = self.start(layout, launch)
                .and_then(|_| wait_for_health(launch.port, Some(self)));
            match started {
                Ok(()) => self.push_log("[desktop] 核心服务已恢复"),
                Err(error) => {
                    self.stop_python();
                    self.push_log(format!("[desktop] 重启失败：{error}"));
                    last_error = error;
                }
            }
        }
        Ok(())
    }

    pub fn kill(&self) {
        self.stopping.store(true, Ordering::Release);
        let _guard = self.lifecycle.lock().unwrap();
        self.stop_python();
        if let Some(mut child) = self.blender_child.lock().unwrap().take() {
            let _ = child.kill();
            let _ = child.wait();
        }
        #[cfg(windows)]
        drop(self.blender_job.lock().unwrap().take());
    }
}

impl Drop for Core {
    fn drop(&mut self) { self.kill(); }
}

/// 等待 `/api/health` 返回 `{"ok": true}`；外部 core（`managed=None`）只看接口。
pub fn wait_for_health(base_port: u16, managed: Option<&Core>) -> Result<(), String> {
    let deadline = Instant::now() + HEALTH_TIMEOUT;
    while Instant::now() < deadline {
        if let Some(reason) = managed.and_then(Core::exited) {
            return Err(reason);
        }
        if healthy(base_port) {
            return Ok(());
        }
        thread::sleep(Duration::from_millis(300));
    }
    Err(format!("等待核心服务超时（{}s）", HEALTH_TIMEOUT.as_secs()))
}

fn healthy(port: u16) -> bool {
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_secs(2)) else { return false };
    let _ = stream.set_read_timeout(Some(Duration::from_secs(2)));
    let request = format!("GET /api/health HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n");
    if stream.write_all(request.as_bytes()).is_err() {
        return false;
    }
    let mut response = String::new();
    let _ = stream.take(64 * 1024).read_to_string(&mut response);
    let compact: String = response.split_whitespace().collect();
    response.starts_with("HTTP/1.1 200") && compact.contains("\"ok\":true")
}

fn blender_healthy(port: u16) -> bool {
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_millis(250)) else { return false };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(500)));
    let _ = stream.set_write_timeout(Some(Duration::from_millis(500)));
    let request = format!("GET /health HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n");
    if stream.write_all(request.as_bytes()).is_err() { return false; }
    let mut response = String::new();
    let _ = stream.take(16 * 1024).read_to_string(&mut response);
    let compact: String = response.split_whitespace().collect();
    response.starts_with("HTTP/1.1 200") && compact.contains("\"ok\":true")
        && compact.contains("\"pluginVersion\":") && compact.contains("\"provenance\":")
}

fn push(log: &Mutex<VecDeque<String>>, file: &Option<Arc<Mutex<File>>>, line: String) {
    if let Some(f) = file {
        let _ = writeln!(f.lock().unwrap(), "{line}");
    }
    let mut log = log.lock().unwrap();
    log.push_back(line);
    while log.len() > LOG_TAIL {
        log.pop_front();
    }
}

fn pipe(stream: impl Read + Send + 'static, log: Arc<Mutex<VecDeque<String>>>, file: Option<Arc<Mutex<File>>>) {
    thread::spawn(move || {
        let mut reader = BufReader::new(stream);
        let mut buf = Vec::new();
        while reader.read_until(b'\n', &mut buf).is_ok_and(|n| n > 0) {
            let line = String::from_utf8_lossy(&buf).trim_end().to_string();
            if !line.is_empty() {
                if cfg!(debug_assertions) {
                    eprintln!("{line}");
                }
                push(&log, &file, line);
            }
            buf.clear();
        }
    });
}

#[cfg(windows)]
fn kill_on_close_job(child: &Child, allow_gui_breakaway: bool) -> Result<win32job::Job, win32job::JobError> {
    use std::os::windows::io::AsRawHandle;
    let job = win32job::Job::create()?;
    let mut info = job.query_extended_limit_info()?;
    info.limit_kill_on_job_close();
    // Only an explicitly launched interactive GUI may opt out. Ordinary engine
    // children still die with the app, while Blender retains unsaved user work.
    if allow_gui_breakaway {
        info.limit_breakaway_ok();
    }
    job.set_extended_limit_info(&mut info)?;
    job.assign_process(child.as_raw_handle() as isize)?;
    Ok(job)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[cfg(windows)]
    #[test]
    fn subprocess_paths_remove_verbatim_prefixes() {
        assert_eq!(process_path(Path::new(r"\\?\C:\Users\测试\若境")), Path::new(r"C:\Users\测试\若境"));
        assert_eq!(process_path(Path::new(r"\\?\UNC\server\share\若境")), Path::new(r"\\server\share\若境"));
        assert_eq!(process_path(Path::new(r"D:\若境")), Path::new(r"D:\若境"));
    }

    #[test]
    fn ordinary_health_endpoint_is_not_a_blender_backend() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let server = thread::spawn(move || {
            let (mut client, _) = listener.accept().unwrap();
            let mut request = [0; 1024];
            client.set_read_timeout(Some(Duration::from_secs(2))).unwrap();
            client.read(&mut request).unwrap();
            client.write_all(b"HTTP/1.1 200 OK\r\nContent-Length: 11\r\nConnection: close\r\n\r\n{\"ok\":true}").unwrap();
        });
        assert!(!blender_healthy(port));
        server.join().unwrap();
    }

    #[test]
    fn occupied_port_is_left_untouched() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let layout = Layout { core: PathBuf::new(), web_dist: PathBuf::new(), bundled_python: PathBuf::new(),
            blender_plugin: PathBuf::new(), bundled_node: PathBuf::new(), home: PathBuf::new() };
        let core = Core::default();
        assert!(core.start_blender_on_port(&layout, port).unwrap_err().contains("占用"));
        assert!(core.blender_child.lock().unwrap().is_none());
        core.kill();
        assert!(TcpListener::bind(("127.0.0.1", port)).is_err());
        drop(listener);
    }

    /// 运行实际随包后端，验证父进程管理；不依赖 Blender GUI，也不修改用户场景。
    #[test]
    #[ignore = "需要先运行 npm run stage:core 准备随包 Node 与插件"]
    fn bundled_blender_lifecycle() {
        let desktop = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let stamp = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos();
        let home = desktop.join(format!("src-tauri/target/blender-test-{}-{stamp}", std::process::id()));
        let mut layout = Layout { core: PathBuf::new(), web_dist: PathBuf::new(), bundled_python: PathBuf::new(),
            // canonicalize produces the same verbatim prefix as installed Tauri
            // resources on Windows; keep it to cover the actual release failure.
            blender_plugin: desktop.join(".stage/dsh-blender-plugin").canonicalize().unwrap(),
            bundled_node: desktop.join(".stage/node/node.exe"), home: home.clone() };
        let port = free_port().unwrap();
        let owner = Core::default();
        owner.start_blender_on_port(&layout, port).unwrap();
        assert!(blender_healthy(port));
        let pid = owner.blender_child.lock().unwrap().as_ref().unwrap().id();
        owner.start_blender_on_port(&layout, port).unwrap();
        assert_eq!(owner.blender_child.lock().unwrap().as_ref().unwrap().id(), pid);

        let borrower = Core::default();
        borrower.start_blender_on_port(&layout, port).unwrap();
        assert!(borrower.blender_child.lock().unwrap().is_none());
        borrower.kill();
        assert!(blender_healthy(port), "复用者退出不能关闭已有后端");
        owner.kill();
        assert!(!blender_healthy(port), "拥有者退出必须释放后端端口");
        assert!(TcpListener::bind(("127.0.0.1", port)).is_ok());

        // 模拟脚本启动失败：失败不能被记录成就绪，也不能留下待回收的进程。
        let broken = home.join("broken-plugin");
        fs::create_dir_all(&broken).unwrap();
        fs::write(broken.join("start-server.mjs"), "process.exit(7)\n").unwrap();
        layout.blender_plugin = broken;
        assert!(owner.start_blender_on_port(&layout, port).unwrap_err().contains("提前退出"));
        assert!(owner.blender_child.lock().unwrap().is_none());
        drop(owner);
        drop(borrower);
        let _ = fs::remove_dir_all(home);
    }
}

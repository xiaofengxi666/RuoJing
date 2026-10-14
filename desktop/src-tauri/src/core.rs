//! Python 核心服务子进程：启动 uvicorn、收集输出、健康检查，退出时连同其子进程一起结束。
use std::collections::VecDeque;
use std::fs::{self, File, OpenOptions};
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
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
    child: Mutex<Option<Child>>,
    #[cfg(windows)]
    job: Mutex<Option<win32job::Job>>,
    log: Arc<Mutex<VecDeque<String>>>,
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

fn open_log(home: &Path) -> Option<File> {
    let dir = home.join("logs");
    fs::create_dir_all(&dir).ok()?;
    let path = dir.join("core.log");
    let rotate = fs::metadata(&path).is_ok_and(|m| m.len() > LOG_ROTATE_BYTES);
    OpenOptions::new().create(true).append(!rotate).write(true).truncate(rotate).open(path).ok()
}

impl Core {
    pub fn push_log(&self, line: impl Into<String>) {
        push(&self.log, &None, line.into());
    }

    pub fn tail(&self, lines: usize) -> String {
        let log = self.log.lock().unwrap();
        let skip = log.len().saturating_sub(lines);
        log.iter().skip(skip).cloned().collect::<Vec<_>>().join("\n")
    }

    pub fn start(&self, layout: &Layout, launch: &Launch) -> Result<(), String> {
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
            .env("PYTHONUNBUFFERED", "1")
            .env("PYTHONIOENCODING", "utf-8")
            .env("PYTHONUTF8", "1");
        if bundled {
            // 不让用户机器上的 Python 环境变量干扰内置运行时。
            cmd.env_remove("PYTHONPATH").env_remove("PYTHONHOME").env("PYTHONNOUSERSITE", "1");
        }
        let mut child = hidden(&mut cmd).spawn().map_err(|e| format!("无法启动 Python（{}）：{e}", python.display()))?;

        // 放入 KILL_ON_JOB_CLOSE 的 Job：壳进程退出（含崩溃）时，core 及其启动的引擎、浏览器一并结束。
        #[cfg(windows)]
        match kill_on_close_job(&child) {
            Ok(job) => *self.job.lock().unwrap() = Some(job),
            Err(e) => self.push_log(format!("[desktop] 无法创建进程 Job：{e}，退出时可能残留子进程")),
        }

        let file = open_log(&layout.home).map(|f| Arc::new(Mutex::new(f)));
        if let Some(f) = &file {
            let stamp = std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map(|d| d.as_secs())
                .unwrap_or(0);
            let _ = writeln!(f.lock().unwrap(), "\n==== core 启动（unix {stamp}，端口 {}）====", launch.port);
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

    pub fn kill(&self) {
        if let Some(mut child) = self.child.lock().unwrap().take() {
            let _ = child.kill();
            let _ = child.wait();
        }
        // 关闭 Job 句柄会结束仍在运行的孙进程。
        #[cfg(windows)]
        drop(self.job.lock().unwrap().take());
    }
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
fn kill_on_close_job(child: &Child) -> Result<win32job::Job, win32job::JobError> {
    use std::os::windows::io::AsRawHandle;
    let job = win32job::Job::create()?;
    let mut info = job.query_extended_limit_info()?;
    info.limit_kill_on_job_close();
    job.set_extended_limit_info(&mut info)?;
    job.assign_process(child.as_raw_handle() as isize)?;
    Ok(job)
}

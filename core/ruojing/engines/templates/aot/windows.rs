//! Windows presentation/input host. Gameplay lives exclusively in the rj_* core.
//! These bindings target the Windows x64 ABI; no external crates or runtime DLLs.
use ruojing_aot_game::*;
use std::{ffi::c_void, mem::zeroed, ptr::{null, null_mut}, time::Instant};

type Handle = *mut c_void;
type WndProc = unsafe extern "system" fn(Handle, u32, usize, isize) -> isize;
#[repr(C)]
struct WndClass {
    style: u32, proc: Option<WndProc>, class_extra: i32, window_extra: i32,
    instance: Handle, icon: Handle, cursor: Handle, background: Handle,
    menu: *const u16, name: *const u16,
}
#[repr(C)]
#[derive(Default, Clone, Copy)]
struct Rect { left: i32, top: i32, right: i32, bottom: i32 }
#[repr(C)]
struct Point { x: i32, y: i32 }
#[repr(C)]
struct Message { hwnd: Handle, message: u32, wparam: usize, lparam: isize, time: u32, point: Point, private: u32 }
#[repr(C)]
struct Paint { dc: Handle, erase: i32, rect: Rect, restore: i32, update: i32, reserved: [u8; 32] }
#[repr(C)]
struct BitmapInfo {
    size: u32, width: i32, height: i32, planes: u16, bits: u16,
    compression: u32, image_size: u32, x_ppm: i32, y_ppm: i32, used: u32, important: u32,
    colors: [u32; 1],
}

#[link(name = "kernel32")]
extern "system" { fn GetModuleHandleW(name: *const u16) -> Handle; }
#[link(name = "user32")]
extern "system" {
    fn RegisterClassW(class: *const WndClass) -> u16;
    fn CreateWindowExW(ex: u32, class: *const u16, title: *const u16, style: u32,
        x: i32, y: i32, w: i32, h: i32, parent: Handle, menu: Handle, instance: Handle, param: Handle) -> Handle;
    fn DefWindowProcW(hwnd: Handle, msg: u32, wp: usize, lp: isize) -> isize;
    fn DestroyWindow(hwnd: Handle) -> i32;
    fn ShowWindow(hwnd: Handle, show: i32) -> i32;
    fn GetMessageW(msg: *mut Message, hwnd: Handle, min: u32, max: u32) -> i32;
    fn TranslateMessage(msg: *const Message) -> i32;
    fn DispatchMessageW(msg: *const Message) -> isize;
    fn SendMessageW(hwnd: Handle, msg: u32, wp: usize, lp: isize) -> isize;
    fn PostQuitMessage(code: i32);
    fn SetWindowLongPtrW(hwnd: Handle, index: i32, value: isize) -> isize;
    fn GetWindowLongPtrW(hwnd: Handle, index: i32) -> isize;
    fn SetTimer(hwnd: Handle, id: usize, ms: u32, proc: Handle) -> usize;
    fn KillTimer(hwnd: Handle, id: usize) -> i32;
    fn BeginPaint(hwnd: Handle, paint: *mut Paint) -> Handle;
    fn EndPaint(hwnd: Handle, paint: *const Paint) -> i32;
    fn InvalidateRect(hwnd: Handle, rect: *const Rect, erase: i32) -> i32;
    fn GetClientRect(hwnd: Handle, rect: *mut Rect) -> i32;
    fn AdjustWindowRectEx(rect: *mut Rect, style: u32, menu: i32, ex: u32) -> i32;
    fn LoadCursorW(instance: Handle, name: *const u16) -> Handle;
    fn FillRect(dc: Handle, rect: *const Rect, brush: Handle) -> i32;
    fn SetProcessDPIAware() -> i32;
    fn MessageBoxW(hwnd: Handle, text: *const u16, title: *const u16, flags: u32) -> i32;
}
#[link(name = "gdi32")]
extern "system" {
    fn CreateCompatibleDC(dc: Handle) -> Handle;
    fn DeleteDC(dc: Handle) -> i32;
    fn CreateDIBSection(dc: Handle, info: *const BitmapInfo, usage: u32, bits: *mut Handle, section: Handle, offset: u32) -> Handle;
    fn CreateSolidBrush(color: u32) -> Handle;
    fn CreateFontW(height: i32, width: i32, angle: i32, orientation: i32, weight: i32,
        italic: u32, underline: u32, strike: u32, charset: u32, out: u32, clip: u32, quality: u32, family: u32, face: *const u16) -> Handle;
    fn SelectObject(dc: Handle, object: Handle) -> Handle;
    fn GetStockObject(index: i32) -> Handle;
    fn DeleteObject(object: Handle) -> i32;
    fn SetTextColor(dc: Handle, color: u32) -> u32;
    fn SetBkMode(dc: Handle, mode: i32) -> i32;
    fn TextOutW(dc: Handle, x: i32, y: i32, text: *const u16, count: i32) -> i32;
    fn Ellipse(dc: Handle, left: i32, top: i32, right: i32, bottom: i32) -> i32;
    fn StretchBlt(dst: Handle, x: i32, y: i32, w: i32, h: i32,
        src: Handle, sx: i32, sy: i32, sw: i32, sh: i32, op: u32) -> i32;
    fn GdiFlush() -> i32;
}

const WM_DESTROY: u32 = 0x0002;
const WM_SIZE: u32 = 0x0005;
const WM_KILLFOCUS: u32 = 0x0008;
const WM_PAINT: u32 = 0x000f;
const WM_CLOSE: u32 = 0x0010;
const WM_KEYDOWN: u32 = 0x0100;
const WM_KEYUP: u32 = 0x0101;
const WM_TIMER: u32 = 0x0113;
const GWLP_USERDATA: i32 = -21;
const STEP: f64 = 1.0 / 60.0;
const HUD: i32 = 48;
fn wide(value: &str) -> Vec<u16> { value.encode_utf16().chain(Some(0)).collect() }
fn color(rgb: u32) -> u32 { ((rgb & 0xff) << 16) | (rgb & 0xff00) | (rgb >> 16) }
fn error(label: &str) -> String { format!("{label}: {}", std::io::Error::last_os_error()) }

struct Canvas { dc: Handle, bitmap: Handle, old_bitmap: Handle, font: Handle, old_font: Handle,
    pixels: Handle, width: i32, height: i32 }
impl Canvas {
    unsafe fn new() -> Result<Self, String> {
        let width = rj_world_width();
        let height = rj_world_height() + HUD + 40;
        if !(64..=4096).contains(&width) || !(64..=4096).contains(&height) {
            return Err("AOT world dimensions out of range".into());
        }
        let dc = CreateCompatibleDC(null_mut());
        if dc.is_null() { return Err(error("CreateCompatibleDC")); }
        let info = BitmapInfo { size: 40, width, height: -height, planes: 1, bits: 32,
            compression: 0, image_size: 0, x_ppm: 0, y_ppm: 0, used: 0, important: 0, colors: [0] };
        let mut pixels = null_mut();
        let bitmap = CreateDIBSection(dc, &info, 0, &mut pixels, null_mut(), 0);
        if bitmap.is_null() { DeleteDC(dc); return Err(error("CreateDIBSection")); }
        let font = CreateFontW(-18, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, wide("Microsoft YaHei UI").as_ptr());
        if font.is_null() { DeleteObject(bitmap); DeleteDC(dc); return Err(error("CreateFontW")); }
        let old_bitmap = SelectObject(dc, bitmap);
        let old_font = SelectObject(dc, font);
        SetBkMode(dc, 1);
        Ok(Self { dc, bitmap, old_bitmap, font, old_font, pixels, width, height })
    }
    unsafe fn fill(&self, rect: Rect, rgb: u32) {
        let brush = CreateSolidBrush(color(rgb));
        FillRect(self.dc, &rect, brush);
        DeleteObject(brush);
    }
    unsafe fn circle(&self, x: i32, y: i32, radius: i32, rgb: u32) {
        let brush = CreateSolidBrush(color(rgb));
        let old_brush = SelectObject(self.dc, brush);
        let old_pen = SelectObject(self.dc, GetStockObject(8)); // NULL_PEN
        Ellipse(self.dc, x - radius, y - radius, x + radius, y + radius);
        SelectObject(self.dc, old_pen); SelectObject(self.dc, old_brush); DeleteObject(brush);
    }
    unsafe fn text(&self, x: i32, y: i32, value: &str, rgb: u32) {
        SetTextColor(self.dc, color(rgb));
        let text = wide(value);
        TextOutW(self.dc, x, y, text.as_ptr(), text.len() as i32 - 1);
    }
    unsafe fn draw(&self, paused: bool) {
        self.fill(Rect { left: 0, top: 0, right: self.width, bottom: self.height }, 0x0d1220);
        self.fill(Rect { left: 0, top: HUD, right: self.width, bottom: HUD + rj_world_height() }, 0x111a2c);
        self.text(16, 13, &format!("得分 {}     {}", rj_score(), if paused { "已暂停 · P / Esc 继续" } else { "收集黄色目标" }), 0xeaf2ff);
        self.circle(rj_target_x(), HUD + rj_target_y(), 10, 0xffd166);
        self.circle(rj_player_x(), HUD + rj_player_y(), 16, 0x62d6ff);
        self.text(16, self.height - 29, "方向键 / WASD 移动    P / Esc 暂停    R 重新开始", 0x9eb2d0);
    }
    unsafe fn save(&self, path: &std::path::Path) -> Result<(), String> {
        GdiFlush();
        let len = self.width as usize * self.height as usize * 4;
        let mut bmp = Vec::with_capacity(54 + len);
        bmp.extend(b"BM"); bmp.extend(((54 + len) as u32).to_le_bytes()); bmp.extend([0u8; 4]);
        bmp.extend(54u32.to_le_bytes()); bmp.extend(40u32.to_le_bytes());
        bmp.extend(self.width.to_le_bytes()); bmp.extend((-self.height).to_le_bytes());
        bmp.extend(1u16.to_le_bytes()); bmp.extend(32u16.to_le_bytes()); bmp.extend([0u8; 24]);
        bmp.extend(std::slice::from_raw_parts(self.pixels as *const u8, len));
        std::fs::write(path, bmp).map_err(|e| e.to_string())
    }
}
impl Drop for Canvas {
    fn drop(&mut self) { unsafe {
        SelectObject(self.dc, self.old_font); SelectObject(self.dc, self.old_bitmap);
        DeleteObject(self.font); DeleteObject(self.bitmap); DeleteDC(self.dc);
    } }
}

struct App { keys: [bool; 256], paused: bool, last: Instant, accumulated: f64,
    canvas: Canvas, paints: u32, paint_failed: bool }
impl App {
    fn release(&mut self) { self.keys.fill(false); self.paused = true; self.accumulated = 0.0; }
    fn key(&mut self, key: usize, down: bool, repeated: bool) {
        if key >= self.keys.len() { return; }
        self.keys[key] = down;
        if !down || repeated { return; }
        match key {
            0x52 => { rj_reset(); self.keys.fill(false); self.paused = false; self.accumulated = 0.0; self.last = Instant::now(); }
            0x50 | 0x1b => { self.paused = !self.paused; self.keys.fill(false); self.accumulated = 0.0; self.last = Instant::now(); }
            0x25..=0x28 | 0x41 | 0x44 | 0x57 | 0x53 => { self.paused = false; }
            _ => {}
        }
    }
    fn step(&mut self) {
        if self.paused { return; }
        let x = i32::from(self.keys[0x27] || self.keys[0x44]) - i32::from(self.keys[0x25] || self.keys[0x41]);
        let y = i32::from(self.keys[0x28] || self.keys[0x53]) - i32::from(self.keys[0x26] || self.keys[0x57]);
        rj_tick(x, y);
    }
    fn update(&mut self) {
        let now = Instant::now();
        self.accumulated += now.duration_since(self.last).as_secs_f64().min(0.1);
        self.last = now;
        while self.accumulated >= STEP { self.step(); self.accumulated -= STEP; }
    }
}

unsafe fn present(hwnd: Handle, dc: Handle, app: &mut App) {
    let mut rect = Rect::default(); GetClientRect(hwnd, &mut rect);
    app.canvas.draw(app.paused);
    let background = CreateSolidBrush(color(0x0d1220)); FillRect(dc, &rect, background); DeleteObject(background);
    let scale = (rect.right as f64 / app.canvas.width as f64).min(rect.bottom as f64 / app.canvas.height as f64);
    let (w, h) = ((app.canvas.width as f64 * scale) as i32, (app.canvas.height as f64 * scale) as i32);
    if w > 0 && h > 0 {
        if StretchBlt(dc, (rect.right - w) / 2, (rect.bottom - h) / 2, w, h,
            app.canvas.dc, 0, 0, app.canvas.width, app.canvas.height, 0x00cc0020) == 0 { app.paint_failed = true; }
        app.paints += 1;
    }
}

unsafe extern "system" fn window_proc(hwnd: Handle, msg: u32, wp: usize, lp: isize) -> isize {
    // Destruction can re-enter this procedure; never keep an App borrow across it.
    if msg == WM_CLOSE { DestroyWindow(hwnd); return 0; }
    if msg == WM_DESTROY { KillTimer(hwnd, 1); SetWindowLongPtrW(hwnd, GWLP_USERDATA, 0); PostQuitMessage(0); return 0; }
    let ptr = GetWindowLongPtrW(hwnd, GWLP_USERDATA) as *mut App;
    if ptr.is_null() { return DefWindowProcW(hwnd, msg, wp, lp); }
    match msg {
        WM_KEYDOWN | WM_KEYUP => { (*ptr).key(wp, msg == WM_KEYDOWN, lp & (1 << 30) != 0); InvalidateRect(hwnd, null(), 0); 0 }
        WM_KILLFOCUS => { (*ptr).release(); InvalidateRect(hwnd, null(), 0); 0 }
        WM_SIZE => { if wp == 1 { (*ptr).release(); } InvalidateRect(hwnd, null(), 0); 0 }
        WM_TIMER => { if wp == 1 { (*ptr).update(); InvalidateRect(hwnd, null(), 0); } 0 }
        0x0014 => 1, // WM_ERASEBKGND: the whole client is double buffered.
        0x0318 => { present(hwnd, wp as Handle, &mut *ptr); 0 } // WM_PRINTCLIENT for window capture
        WM_PAINT => {
            let mut paint: Paint = zeroed();
            let dc = BeginPaint(hwnd, &mut paint);
            present(hwnd, dc, &mut *ptr);
            EndPaint(hwnd, &paint); 0
        }
        _ => DefWindowProcW(hwnd, msg, wp, lp),
    }
}

unsafe fn smoke(hwnd: Handle, app: *mut App, screenshot: &std::path::Path) -> Result<(), String> {
    // Input is delivered through the actual HWND procedure. Only the clock is deterministic.
    SendMessageW(hwnd, WM_KEYDOWN, 0x27, 0);
    for _ in 0..20 { (*app).step(); }
    SendMessageW(hwnd, WM_KEYUP, 0x27, 0);
    if rj_player_x() != 160 || rj_score() != 1 { return Err("native movement/collection failed".into()); }
    SendMessageW(hwnd, WM_KEYDOWN, 0x50, 0);
    SendMessageW(hwnd, WM_KEYDOWN, 0x50, 1 << 30); // holding pause must not toggle twice
    let ticks = rj_ticks(); (*app).step();
    if !(*app).paused || rj_ticks() != ticks { return Err("native pause failed".into()); }
    SendMessageW(hwnd, WM_KEYDOWN, 0x52, 0);
    if rj_score() != 0 || rj_ticks() != 0 || rj_player_x() != 80 || rj_player_y() != 180 {
        return Err("native restart failed".into());
    }
    SendMessageW(hwnd, WM_KEYDOWN, 0x41, 0);
    for _ in 0..40 { (*app).step(); }
    if rj_player_x() != 16 { return Err("native boundary collision failed".into()); }
    SendMessageW(hwnd, WM_KILLFOCUS, 0, 0); (*app).step();
    if !(*app).paused || (*app).keys.iter().any(|v| *v) || rj_ticks() != 40 { return Err("native focus release failed".into()); }
    SendMessageW(hwnd, WM_KEYDOWN, 0x52, 0);
    for key in [0x27, 0x28, 0x25, 0x26] {
        SendMessageW(hwnd, WM_KEYDOWN, key, 0);
        for _ in 0..60 { (*app).step(); }
        SendMessageW(hwnd, WM_KEYUP, key, 0);
    }
    InvalidateRect(hwnd, null(), 0); SendMessageW(hwnd, WM_PAINT, 0, 0);
    if (*app).paints == 0 || (*app).paint_failed { return Err("native window paint failed".into()); }
    GdiFlush();
    let pixels = std::slice::from_raw_parts((*app).canvas.pixels as *const u32, ((*app).canvas.width * (*app).canvas.height) as usize);
    let pixel = pixels[((HUD + rj_player_y()) * (*app).canvas.width + rj_player_x()) as usize] & 0x00ffffff;
    if pixel != 0x62d6ff { return Err(format!("native player pixel missing: {pixel:x}")); }
    (*app).canvas.save(screenshot)?;
    println!("RUOJING_AOT_WINDOW {{\"platform\":\"windows\",\"hash\":{},\"score\":{},\"ticks\":{},\"player_x\":{},\"player_y\":{},\"paints\":{},\"checks\":[\"movement\",\"collection\",\"pause\",\"restart\",\"collision\",\"focus_release\",\"render\"]}}",
        rj_state_hash(), rj_score(), rj_ticks(), rj_player_x(), rj_player_y(), (*app).paints);
    Ok(())
}

pub fn run(screenshot: Option<&std::path::Path>) -> Result<(), String> { unsafe {
    SetProcessDPIAware();
    let instance = GetModuleHandleW(null());
    let class_name = wide("RuoJingAOTWindow");
    let class = WndClass { style: 3, proc: Some(window_proc), class_extra: 0, window_extra: 0,
        instance, icon: null_mut(), cursor: LoadCursorW(null_mut(), 32512usize as *const u16),
        background: null_mut(), menu: null(), name: class_name.as_ptr() };
    if RegisterClassW(&class) == 0 { return Err(error("RegisterClassW")); }
    rj_reset();
    let mut app = Box::new(App { keys: [false; 256], paused: false, last: Instant::now(), accumulated: 0.0,
        canvas: Canvas::new()?, paints: 0, paint_failed: false });
    let style = 0x00cf0000; // WS_OVERLAPPEDWINDOW, initially hidden
    let mut rect = Rect { left: 0, top: 0, right: app.canvas.width, bottom: app.canvas.height };
    AdjustWindowRectEx(&mut rect, style, 0, 0);
    let hwnd = CreateWindowExW(0, class_name.as_ptr(), wide("若境 AOT · 收集星光").as_ptr(), style,
        i32::MIN, i32::MIN, rect.right - rect.left, rect.bottom - rect.top,
        null_mut(), null_mut(), instance, null_mut());
    if hwnd.is_null() { return Err(error("CreateWindowExW")); }
    SetWindowLongPtrW(hwnd, GWLP_USERDATA, (&mut *app as *mut App) as isize);
    let result = if let Some(path) = screenshot {
        smoke(hwnd, &mut *app as *mut App, path)
    } else if SetTimer(hwnd, 1, 8, null_mut()) == 0 {
        Err(error("SetTimer"))
    } else {
        ShowWindow(hwnd, 5);
        let mut message: Message = zeroed();
        loop {
            let status = GetMessageW(&mut message, null_mut(), 0, 0);
            if status == 0 { break Ok(()); }
            if status < 0 { break Err(error("GetMessageW")); }
            TranslateMessage(&message); DispatchMessageW(&message);
        }
    };
    // HWND never outlives its App; GDI resources drop after callbacks have stopped.
    if GetWindowLongPtrW(hwnd, GWLP_USERDATA) != 0 { DestroyWindow(hwnd); }
    result
} }

pub fn show_error(message: &str) { unsafe {
    MessageBoxW(null_mut(), wide(message).as_ptr(), wide("AOT 启动失败").as_ptr(), 0x10);
} }

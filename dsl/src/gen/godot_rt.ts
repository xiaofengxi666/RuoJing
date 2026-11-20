// Godot 标准库支持代码：随工程导出到 scripts/rj.gd 的 GDScript 源码（不是解释器）。
// 与 gen/web.ts 里的 rj.js 逐函数对应——同一套步进顺序、同一套 AABB 物理、同一个随机数算法，
// 数值全部用 64 位浮点，所以同一份 .rj 加同一串输入在两个引擎里得到同样的逻辑状态。
// 生成的 scripts/main.gd 继承本脚本，只提供数据（rj_setup）和编译后的处理器函数。

export const GODOT_RT = `extends Node
## 若境 DSL 的 Godot 支持库。由 rjc 生成，请勿手改。

class RjEntity extends RefCounted:
	var id: int = 0
	var type: String = ""
	var pos = {"x": 0.0, "y": 0.0, "z": 0.0}
	var rot = {"x": 0.0, "y": 0.0, "z": 0.0}
	var yaw = 0.0
	var scl = {"x": 1.0, "y": 1.0, "z": 1.0}
	var vel = {"x": 0.0, "y": 0.0, "z": 0.0}
	var mv = {"x": 0.0, "y": 0.0, "z": 0.0}
	var rot_vel = null
	var grounded = false
	var alive = true
	var dead = false
	var props = {}
	var obj = null
	var col = null
	var trigger = false
	var rb = null
	var tag = ""
	var handlers = {}
	var draw = null
	var tex = null
	# 层级：pos 是世界坐标；挂接时 rot / yaw / scl / off 相对父实体。
	# wm 是世界旋转矩阵（行主序 3x3），we 是渲染用的世界欧拉角（弧度），ws 是世界缩放
	var parent = null
	var off = {"x": 0.0, "y": 0.0, "z": 0.0}
	var wm = null
	var we = {"x": 0.0, "y": 0.0, "z": 0.0}
	var ws = {"x": 1.0, "y": 1.0, "z": 1.0}
	var stamp = 0
	var refs = {}
	# 动画：s0 是出生时的缩放，tint 是颜色轨道写入的显示颜色
	var s0 = {"x": 1.0, "y": 1.0, "z": 1.0}
	var tint = null
	var tint_on = null
	var adefs = null
	var an = null
	var model_name = ""
	var model_loop = true
	var model_speed = 1.0
	var model_player = null

class RjCanvas extends Node2D:
	var host = null
	func _draw() -> void:
		if host != null:
			host.draw_2d(self)

const GRAVITY = 9.8
const D2R = PI / 180.0
const KEYMAP = {"jump": [KEY_SPACE], "action": [KEY_ENTER, KEY_E], "pause": [KEY_ESCAPE, KEY_P]}

# ===== 由生成的 main.gd 在 rj_setup() 里填充 =====
var DIM = "2d"
var MATS = {}
var AUDIOS = {}
var TYPES = {}
var INITIAL = []
var UIS = []
var PADS = []
var CAM = {}
var LIGHTS = []
var SKY = {"color": "#10131a", "fog": 0.0}
var EXT = {"w": 20.0, "h": 15.0}
var W = []
var S = {}

# ===== 运行状态 =====
var INIT_S = {}
var g_ents = []
var g_contacts = {}
var g_over = false
var g_result = ""
var g_msg = ""
var g_time = 0.0
var g_paused = false
var g_seq = 0
var g_stamp = 0

var in_joy = null
var in_pad = {}
var in_pressed = {}
var in_tap = false
var in_ptr = {"x": 0.0, "y": 0.0}
var tracing = false
var seed_state = -1

var world = null
var camera = null
var canvas = null
var cam_pos = {"x": 0.0, "y": 0.0, "z": 0.0}
var cam_init = false
var ui_root = null
var over_panel = null
var over_title = null
var over_msg = null
var joy_touch = -1

func rj_setup() -> void:
	pass

func whens_tick() -> void:
	pass

func _ready() -> void:
	rj_setup()
	INIT_S = S.duplicate(true)
	if DIM == "3d":
		_build_world_3d()
	else:
		_build_world_2d()
	_build_ui()
	for inst in INITIAL:
		spawn_ent(inst["type"], _inst_at(inst))
	var trace_path = _user_arg("--rj-trace=")
	if trace_path != "":
		_run_trace_file(trace_path, _user_arg("--rj-out="))

func _user_arg(prefix: String) -> String:
	for a in OS.get_cmdline_user_args():
		if a.begins_with(prefix):
			return a.substr(prefix.length())
	return ""

func _inst_at(inst):
	if inst.has("pos"):
		return inst["pos"]
	if inst.has("at"):
		return inst["at"].call()
	return null

# ===== 向量/数值助手（DSL 运算符的通用实现）=====
func rj_isv(v) -> bool:
	return typeof(v) == TYPE_DICTIONARY and v.has("x")

func _op(a, b, op: int):
	match op:
		0: return a + b
		1: return a - b
		2: return a * b
		3: return a / b
	return fmod(a, b)

func _vop(a, b, op: int):
	var A = rj_isv(a)
	var B = rj_isv(b)
	var r = {"x": _op(a["x"] if A else a, b["x"] if B else b, op), "y": _op(a["y"] if A else a, b["y"] if B else b, op)}
	if (A and a.has("z")) or (B and b.has("z")):
		r["z"] = _op(a.get("z", 0.0) if A else a, b.get("z", 0.0) if B else b, op)
	return r

func rj_add(a, b):
	if rj_isv(a) or rj_isv(b):
		return _vop(a, b, 0)
	if typeof(a) == TYPE_STRING or typeof(b) == TYPE_STRING:
		return rj_str(a) + rj_str(b)
	return a + b

func rj_sub(a, b):
	return _vop(a, b, 1) if rj_isv(a) or rj_isv(b) else a - b

func rj_mul(a, b):
	return _vop(a, b, 2) if rj_isv(a) or rj_isv(b) else a * b

func rj_div(a, b):
	return _vop(a, b, 3) if rj_isv(a) or rj_isv(b) else a / b

func rj_mod(a, b):
	return _vop(a, b, 4) if rj_isv(a) or rj_isv(b) else fmod(a, b)

func rj_neg(a):
	if rj_isv(a):
		var r = {"x": -a["x"], "y": -a["y"]}
		if a.has("z"):
			r["z"] = -a["z"]
		return r
	return -a

func rj_eq(a, b) -> bool:
	if rj_isv(a) or rj_isv(b):
		var A = rj_isv(a)
		var B = rj_isv(b)
		var za = A and a.has("z")
		var zb = B and b.has("z")
		if za != zb:
			return false
		if (a["x"] if A else a) != (b["x"] if B else b) or (a["y"] if A else a) != (b["y"] if B else b):
			return false
		return not za or a["z"] == b["z"]
	if typeof(a) != typeof(b):
		# 整数与浮点按数值比较，其余类型不同即不等
		return a == b if typeof(a) in [TYPE_INT, TYPE_FLOAT] and typeof(b) in [TYPE_INT, TYPE_FLOAT] else false
	return a == b

func rj_vlen(v):
	var z = v.get("z", 0.0)
	return sqrt(v["x"] * v["x"] + v["y"] * v["y"] + z * z)

func rj_vdist(a, b):
	return rj_vlen(rj_sub(a, b))

func rj_vnorm(v):
	var l = rj_vlen(v)
	if l == 0.0 or is_nan(l):
		l = 1.0
	return rj_div(v, l)

func rj_vabs(v):
	if rj_isv(v):
		var r = {"x": abs(v["x"]), "y": abs(v["y"])}
		if v.has("z"):
			r["z"] = abs(v["z"])
		return r
	return abs(v)

func rj_clamp(v, lo, hi):
	return max(lo, min(hi, v))

func rj_round(v):
	return floor(v + 0.5)

func rj_num(v):
	if typeof(v) == TYPE_BOOL:
		return 1.0 if v else 0.0
	return float(v)

func rj_trunc(v):
	var n = rj_num(v)
	return floor(n) if n >= 0.0 else ceil(n)

func rj_str(v) -> String:
	match typeof(v):
		TYPE_STRING:
			return v
		TYPE_BOOL:
			return "true" if v else "false"
		TYPE_NIL:
			return "null"
		TYPE_INT:
			return str(v)
		TYPE_FLOAT:
			if is_nan(v):
				return "NaN"
			if is_inf(v):
				return "Infinity" if v > 0.0 else "-Infinity"
			if v == floor(v) and abs(v) < 1e15:
				return str(int(v))
			for d in range(1, 18):
				var s = String.num(v, d)
				if float(s) == v:
					return s
			return String.num(v, 17)
	return "[object Object]"

# 随机数：平时用引擎随机数；轨迹验证时切到固定种子的 mulberry32（与 Web 支持库同一算法）
func rj_set_seed(value) -> void:
	seed_state = -1 if value == null else int(value) & 0xFFFFFFFF

func _rnd() -> float:
	if seed_state < 0:
		return randf()
	seed_state = (seed_state + 0x6d2b79f5) & 0xFFFFFFFF
	var t = ((seed_state ^ (seed_state >> 15)) * (1 | seed_state)) & 0xFFFFFFFF
	t = ((t + (((t ^ (t >> 7)) * (61 | t)) & 0xFFFFFFFF)) & 0xFFFFFFFF) ^ t
	return float((t ^ (t >> 14)) & 0xFFFFFFFF) / 4294967296.0

func rj_rand(a = null, b = null):
	if a == null:
		return _rnd()
	return a + _rnd() * (b - a)

func rj_randi(a, b):
	return floor(rj_rand(a, b + 1.0))

func rj_hx(r, g, b) -> String:
	return "#%02x%02x%02x" % [int(rj_round(rj_clamp(r, 0.0, 1.0) * 255.0)), int(rj_round(rj_clamp(g, 0.0, 1.0) * 255.0)), int(rj_round(rj_clamp(b, 0.0, 1.0) * 255.0))]

func rj_hxa(r, g, b, _a = 1.0) -> String:
	return rj_hx(r, g, b)

func rj_cp(c, k):
	var shifts = {"r": 16, "g": 8, "b": 0}
	if not shifts.has(k):
		return 1.0
	var n = ("0x" + rj_str(c).substr(1)).hex_to_int()
	return float((n >> shifts[k]) & 255) / 255.0

# ===== 输入 =====
func _held(codes) -> bool:
	if tracing:
		return false
	for code in codes:
		if Input.is_physical_key_pressed(code):
			return true
	return false

func rj_in_axis2(axis):
	if axis != "move":
		return {"x": 0.0, "y": 0.0}
	var x = (1.0 if _held([KEY_D, KEY_RIGHT]) else 0.0) - (1.0 if _held([KEY_A, KEY_LEFT]) else 0.0)
	var y = (1.0 if _held([KEY_W, KEY_UP]) else 0.0) - (1.0 if _held([KEY_S, KEY_DOWN]) else 0.0)
	if in_joy != null:
		x += in_joy["x"]
		y += in_joy["y"]
	var l = sqrt(x * x + y * y)
	if l > 1.0:
		return {"x": x / l, "y": y / l}
	return {"x": x, "y": y}

func rj_in_down(key) -> bool:
	return in_pad.has(key) or _held(KEYMAP.get(key, []))

func rj_in_pressed(key) -> bool:
	return in_pressed.has(key)

func rj_in_pointer():
	return in_ptr

func rj_in_tap() -> bool:
	return in_tap

func _after_frame() -> void:
	in_pressed = {}
	in_tap = false

func _reset_input() -> void:
	in_joy = null
	in_pad = {}
	in_pressed = {}
	in_tap = false

func _input(event) -> void:
	if tracing:
		return
	if event is InputEventKey:
		if event.pressed and not event.echo:
			for key in KEYMAP:
				if KEYMAP[key].has(event.physical_keycode):
					in_pressed[key] = true
			if event.physical_keycode == KEY_ESCAPE or event.physical_keycode == KEY_P:
				g_paused = not g_paused
	elif event is InputEventScreenTouch:
		var size = get_viewport().get_visible_rect().size
		if event.pressed and joy_touch < 0 and event.position.x < 200.0 and event.position.y > size.y - 200.0:
			joy_touch = event.index
			_joy_at(event.position, size)
		elif not event.pressed and event.index == joy_touch:
			joy_touch = -1
			in_joy = null
	elif event is InputEventScreenDrag:
		if event.index == joy_touch:
			_joy_at(event.position, get_viewport().get_visible_rect().size)
	elif event is InputEventMouseMotion:
		var area = get_viewport().get_visible_rect().size
		in_ptr = {"x": event.position.x / area.x * 2.0 - 1.0, "y": 1.0 - event.position.y / area.y * 2.0}

func _unhandled_input(event) -> void:
	if tracing:
		return
	if (event is InputEventMouseButton or event is InputEventScreenTouch) and event.pressed:
		in_tap = true

func _joy_at(p, size) -> void:
	var dx = (p.x - 84.0) / 60.0
	var dy = (p.y - (size.y - 84.0)) / 60.0
	var l = sqrt(dx * dx + dy * dy)
	if l > 1.0:
		dx /= l
		dy /= l
	in_joy = {"x": dx, "y": -dy}

func _notification(what) -> void:
	if what == NOTIFICATION_APPLICATION_FOCUS_OUT and not tracing:
		in_joy = null
		g_paused = true

# ===== 实体行为 =====
func rj_move(E, v) -> void:
	if DIM == "3d":
		E.mv["x"] = v["x"]
		if v.has("z"):
			E.mv["y"] = v.get("y", 0.0)
			E.mv["z"] = v["z"]
		else:
			E.mv["y"] = 0.0
			E.mv["z"] = -v.get("y", 0.0)
	else:
		E.mv["x"] = v["x"]
		E.mv["y"] = v.get("y", v.get("z", 0.0))

func rj_move_to(E, v) -> void:
	E.pos["x"] = v["x"]
	if DIM == "3d":
		if v.has("z"):
			E.pos["y"] = v.get("y", 0.0)
			E.pos["z"] = v["z"]
		else:
			E.pos["z"] = -v.get("y", 0.0)
	else:
		E.pos["y"] = v.get("y", v.get("z", 0.0))

func rj_impulse(E, v) -> void:
	E.vel["x"] += v["x"]
	if DIM == "3d":
		E.vel["y"] += v.get("y", 0.0)
		E.vel["z"] += v.get("z", 0.0)
	else:
		E.vel["y"] += v.get("y", v.get("z", 0.0))

func rj_spin(E, v) -> void:
	if DIM == "3d":
		E.rot_vel = {"x": v.get("x", 0.0), "y": v.get("y", 0.0), "z": v.get("z", 0.0)}
	else:
		E.rot_vel = {"x": 0.0, "y": 0.0, "z": v.get("z", v.get("x", 0.0))}

func rj_face(E, v) -> void:
	if DIM == "3d":
		var dx = v["x"]
		var dz = v["z"] if v.has("z") else -v.get("y", 0.0)
		if dx != 0.0 or dz != 0.0:
			E.yaw = atan2(dx, dz)
	elif v["x"] != 0.0 or v["y"] != 0.0:
		E.rot["z"] = atan2(v["y"], v["x"]) * 180.0 / PI

func rj_destroy(e) -> void:
	if e != null:
		e.dead = true

# ===== 层级：子实体跟随父实体（与 Web 支持库的 rotMat / place / syncTree 同一套算式）=====
# 欧拉顺序与渲染一致：R = Rx · Ry · Rz，绕 Y 的角度含 yaw
func _rot_mat(r, yaw):
	var a = r["x"] * D2R
	var b = r["y"] * D2R + yaw
	var c = r["z"] * D2R
	var ca = cos(a)
	var sa = sin(a)
	var cb = cos(b)
	var sb = sin(b)
	var cc = cos(c)
	var sc = sin(c)
	return [
		cb * cc, -cb * sc, sb,
		ca * sc + sa * cc * sb, ca * cc - sa * sc * sb, -sa * cb,
		sa * sc - ca * cc * sb, sa * cc + ca * sc * sb, ca * cb,
	]

func _mul_mat(a, b):
	return [
		a[0] * b[0] + a[1] * b[3] + a[2] * b[6], a[0] * b[1] + a[1] * b[4] + a[2] * b[7], a[0] * b[2] + a[1] * b[5] + a[2] * b[8],
		a[3] * b[0] + a[4] * b[3] + a[5] * b[6], a[3] * b[1] + a[4] * b[4] + a[5] * b[7], a[3] * b[2] + a[4] * b[5] + a[5] * b[8],
		a[6] * b[0] + a[7] * b[3] + a[8] * b[6], a[6] * b[1] + a[7] * b[4] + a[8] * b[7], a[6] * b[2] + a[7] * b[5] + a[8] * b[8],
	]

func _euler_of(m, out) -> void:
	out["y"] = asin(rj_clamp(m[2], -1.0, 1.0))
	if abs(m[2]) < 0.9999999:
		out["x"] = atan2(-m[5], m[8])
		out["z"] = atan2(-m[1], m[0])
	else:
		out["x"] = atan2(m[7], m[4])
		out["z"] = 0.0

# 世界旋转矩阵：子实体在 _place 里算好；根实体按需现算，下次 _place 时作废
func _mat_of(e):
	if e.wm == null:
		e.wm = _rot_mat(e.rot, e.yaw)
	return e.wm

func _place(e) -> void:
	var p = e.parent
	if p == null:
		e.wm = null
		e.we["x"] = e.rot["x"] * D2R
		e.we["y"] = e.rot["y"] * D2R + e.yaw
		e.we["z"] = e.rot["z"] * D2R
		e.ws["x"] = e.scl["x"]
		e.ws["y"] = e.scl["y"]
		e.ws["z"] = e.scl["z"]
		return
	var m = _mat_of(p)
	var x = e.off["x"] * p.ws["x"]
	var y = e.off["y"] * p.ws["y"]
	var z = e.off["z"] * p.ws["z"]
	e.pos["x"] = p.pos["x"] + (m[0] * x + m[1] * y + m[2] * z)
	e.pos["y"] = p.pos["y"] + (m[3] * x + m[4] * y + m[5] * z)
	e.pos["z"] = p.pos["z"] + (m[6] * x + m[7] * y + m[8] * z)
	e.wm = _mul_mat(m, _rot_mat(e.rot, e.yaw))
	_euler_of(e.wm, e.we)
	e.ws["x"] = p.ws["x"] * e.scl["x"]
	e.ws["y"] = p.ws["y"] * e.scl["y"]
	e.ws["z"] = p.ws["z"] * e.scl["z"]

# 从根往下重算 e 这条链
func _refresh(e, depth) -> void:
	if e.parent != null and depth < 32:
		_refresh(e.parent, depth + 1)
	_place(e)

func _sync_ent(e, stamp, depth) -> void:
	if e.stamp == stamp:
		return
	e.stamp = stamp
	if e.parent != null and depth < 32:
		_sync_ent(e.parent, stamp, depth + 1)
	_place(e)

func _sync_tree() -> void:
	g_stamp += 1
	for e in g_ents:
		_sync_ent(e, g_stamp, 0)

func _root_of(e):
	var n = 0
	while e.parent != null and n < 32:
		e = e.parent
		n += 1
	return e

func _same_tree(a, b) -> bool:
	if a.parent == null and b.parent == null:
		return false
	return _root_of(a) == _root_of(b)

func _kill_orphans() -> void:
	for e in g_ents:
		var p = e.parent
		var n = 0
		while p != null and not e.dead and n < 32:
			if p.dead:
				e.dead = true
			p = p.parent
			n += 1

# attach / detach 只改变位置关系：实体自己的 rotation / scale 数值不变，挂接后按相对父实体解释
func rj_attach(c, p, off = null) -> void:
	if c == null or p == null or c == p:
		return
	var q = p
	var n = 0
	while q != null and n < 32:
		if q == c:
			return
		q = q.parent
		n += 1
	_refresh(p, 0)
	if off != null:
		c.off = {"x": off["x"], "y": off.get("y", 0.0), "z": off.get("z", 0.0)}
	else:
		var m = _mat_of(p)
		var dx = c.pos["x"] - p.pos["x"]
		var dy = c.pos["y"] - p.pos["y"]
		var dz = c.pos["z"] - p.pos["z"]
		c.off = {
			"x": (m[0] * dx + m[3] * dy + m[6] * dz) / (p.ws["x"] if p.ws["x"] != 0.0 else 1.0),
			"y": (m[1] * dx + m[4] * dy + m[7] * dz) / (p.ws["y"] if p.ws["y"] != 0.0 else 1.0),
			"z": (m[2] * dx + m[5] * dy + m[8] * dz) / (p.ws["z"] if p.ws["z"] != 0.0 else 1.0),
		}
	c.parent = p
	c.vel["x"] = 0.0
	c.vel["y"] = 0.0
	c.vel["z"] = 0.0
	_place(c)

func rj_detach(c) -> void:
	if c == null or c.parent == null:
		return
	_refresh(c, 0)
	c.parent = null
	_place(c)

func _init_ent(E, d, parent, kid) -> void:
	E.adefs = d.get("anims")
	if kid != null:
		E.parent = parent
		E.off = {"x": kid["at"][0], "y": kid["at"][1], "z": kid["at"][2]}
		if kid.has("rot"):
			E.rot = {"x": kid["rot"][0], "y": kid["rot"][1], "z": kid["rot"][2]}
		if kid.has("scale"):
			E.scl = {"x": kid["scale"][0], "y": kid["scale"][1], "z": kid["scale"][2]}
	E.s0 = E.scl.duplicate()
	_place(E)

# ===== 关键帧动画（与 Web 支持库的 sample / stepAnims 同一套算式）=====
func _sample(tr, ts, smooth):
	var t = tr["t"]
	var v = tr["v"]
	var n = t.size()
	if ts <= t[0]:
		return v[0]
	if ts >= t[n - 1]:
		return v[n - 1]
	var i = 1
	while t[i] < ts:
		i += 1
	var u = (ts - t[i - 1]) / (t[i] - t[i - 1])
	if smooth:
		u = u * u * (3.0 - 2.0 * u)
	var a = v[i - 1]
	var b = v[i]
	return [a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u, a[2] + (b[2] - a[2]) * u]

func _hex2(v) -> String:
	return "%02x" % int(rj_round(rj_clamp(v, 0.0, 255.0)))

func _anim_index(E, key) -> int:
	if E == null or E.adefs == null:
		return -1
	for i in range(E.adefs.size()):
		if E.adefs[i]["name"] == key:
			return i
	return -1

func rj_model_play(E, clip_name, loop = true, speed = 1.0) -> void:
	if E == null or E.dead or E.obj == null or str(clip_name).is_empty() or not is_finite(float(speed)) or speed <= 0:
		return
	if E.model_name == clip_name and E.model_loop == loop and E.model_speed == speed:
		return
	rj_model_stop(E)
	E.model_name = clip_name
	E.model_loop = loop
	E.model_speed = speed
	for player in E.obj.find_children("*", "AnimationPlayer", true, false):
		if not player.has_animation(clip_name):
			continue
		# Imported Animation resources may be shared by spawned instances. Copy each library once.
		if not player.has_meta("rj_model_libraries"):
			for library_name in player.get_animation_library_list():
				var library = player.get_animation_library(library_name).duplicate(true)
				player.remove_animation_library(library_name)
				player.add_animation_library(library_name, library)
			player.set_meta("rj_model_libraries", true)
		var animation = player.get_animation(clip_name)
		animation.loop_mode = Animation.LOOP_LINEAR if loop else Animation.LOOP_NONE
		player.play(clip_name, -1.0, speed)
		E.model_player = player
		return
	push_warning("[rj] 模型缺少动作：" + str(clip_name))

func rj_model_stop(E) -> void:
	if E == null:
		return
	if is_instance_valid(E.model_player):
		E.model_player.stop()
	E.model_player = null
	E.model_name = ""

func rj_model_on(E, clip_name) -> bool:
	return E != null and not E.dead and E.model_name == clip_name and is_instance_valid(E.model_player) and E.model_player.is_playing()

func rj_anim_play(E, key) -> void:
	var i = _anim_index(E, key)
	if i < 0:
		return
	var a = E.adefs[i]
	var st = E.an[i]
	st["on"] = true
	st["t"] = 0.0
	st["lp"] = a["position"]["v"][0] if a.has("position") else null
	st["lr"] = a["rotation"]["v"][0] if a.has("rotation") else null

func rj_anim_stop(E, key) -> void:
	var i = _anim_index(E, key)
	if i >= 0:
		E.an[i]["on"] = false

func rj_anim_on(E, key) -> bool:
	var i = _anim_index(E, key)
	return i >= 0 and E.an[i]["on"]

func _init_anims(E) -> void:
	if E.adefs == null:
		return
	E.an = []
	for a in E.adefs:
		E.an.append({"on": false, "t": 0.0, "lp": null, "lr": null})
	for a in E.adefs:
		if a["auto"]:
			rj_anim_play(E, a["name"])

func _step_anims(E, dt) -> void:
	var defs = E.adefs
	if defs == null:
		return
	for i in range(defs.size()):
		var st = E.an[i]
		if not st["on"]:
			continue
		var a = defs[i]
		var d = a["d"]
		st["t"] += dt
		var ts = st["t"]
		if a["mode"] == "loop" and d > 0.0:
			if ts >= d:
				ts -= d * floor(ts / d)
				st["t"] = ts
		elif a["mode"] == "pingpong" and d > 0.0:
			var period = 2.0 * d
			if ts >= period:
				ts -= period * floor(ts / period)
				st["t"] = ts
			if ts > d:
				ts = period - ts
		elif ts >= d:
			ts = d
			st["on"] = false
		if a.has("position"):
			var pv = _sample(a["position"], ts, a["ease"])
			var pl = st["lp"]
			var to = E.off if E.parent != null else E.pos
			to["x"] += pv[0] - pl[0]
			to["y"] += pv[1] - pl[1]
			to["z"] += pv[2] - pl[2]
			st["lp"] = pv
		if a.has("rotation"):
			var rv = _sample(a["rotation"], ts, a["ease"])
			var rl = st["lr"]
			E.rot["x"] += rv[0] - rl[0]
			E.rot["y"] += rv[1] - rl[1]
			E.rot["z"] += rv[2] - rl[2]
			st["lr"] = rv
		if a.has("scale"):
			var sv = _sample(a["scale"], ts, a["ease"])
			E.scl["x"] = E.s0["x"] * sv[0]
			E.scl["y"] = E.s0["y"] * sv[1]
			E.scl["z"] = E.s0["z"] * sv[2]
		if a.has("color"):
			var cv = _sample(a["color"], ts, a["ease"])
			E.tint = "#" + _hex2(cv[0]) + _hex2(cv[1]) + _hex2(cv[2])

# ===== 生成与销毁 =====
func _fresh_handlers(h):
	var out = h.duplicate()
	if h.has("timer"):
		var timers = []
		for tm in h["timer"]:
			timers.append({"interval": tm[0], "fn": tm[1], "t": 0.0})
		out["timer"] = timers
	return out

func _half_of(col, scl):
	var p = col.get("p", {})
	match col["shape"]:
		"sphere":
			var r = p.get("radius", 0.5)
			return {"x": r * scl["x"], "y": r * scl["y"], "z": r * scl["z"]}
		"capsule":
			var r = p.get("radius", 0.5)
			return {"x": r * scl["x"], "y": p.get("height", 1.8) / 2.0 * scl["y"], "z": r * scl["z"]}
		"plane":
			return {"x": p.get("width", 10.0) / 2.0 * scl["x"], "y": 0.05, "z": p.get("height", 10.0) / 2.0 * scl["z"]}
		"cylinder", "cone":
			var r = p.get("radius", 0.5)
			return {"x": r * scl["x"], "y": p.get("height", 1.0) / 2.0 * scl["y"], "z": r * scl["z"]}
		"torus":
			var r = p.get("radius", 0.5) + p.get("tube", 0.15)
			return {"x": r * scl["x"], "y": p.get("tube", 0.15) * scl["y"], "z": r * scl["z"]}
	return {"x": p.get("width", 1.0) / 2.0 * scl["x"], "y": p.get("height", 1.0) / 2.0 * scl["y"], "z": p.get("depth", 1.0) / 2.0 * scl["z"]}

func spawn_ent(type, at = null, parent = null, kid = null):
	if not TYPES.has(type):
		push_error("未知实体类型 " + rj_str(type))
		return null
	var t = TYPES[type]
	var d = t["desc"]
	var E = RjEntity.new()
	g_seq += 1
	E.id = g_seq
	E.type = type
	E.trigger = d.get("trigger", false)
	E.rb = d.get("rb")
	var tags = d.get("tags", [])
	E.tag = tags[0] if tags.size() > 0 else type
	E.handlers = _fresh_handlers(t.get("h", {}))
	if at != null:
		E.pos["x"] = at.get("x", 0.0)
		E.pos["y"] = at.get("y", 0.0)
		if DIM == "3d":
			E.pos["z"] = at.get("z", 0.0)
	if d.has("rot"):
		var r = d["rot"]
		if DIM == "3d":
			E.rot = {"x": r.get("x", 0.0), "y": r.get("y", 0.0), "z": r.get("z", 0.0)}
		else:
			var rz = r.get("z", 0.0)
			E.rot = {"x": 0.0, "y": 0.0, "z": rz if rz != 0.0 else r.get("x", 0.0)}
	if d.has("scale"):
		var s = d["scale"]
		E.scl = {"x": s.get("x", 1.0), "y": s.get("y", 1.0), "z": s.get("z", 1.0) if DIM == "3d" else 1.0}
	_init_ent(E, d, parent, kid)
	t["props"].call(E)
	if DIM == "3d":
		E.obj = _build_mesh(d)
	elif d.has("mesh"):
		E.draw = d["mesh"]
	if d.has("collider") and d["collider"]["shape"] != "none":
		E.col = _half_of(d["collider"], E.ws)
	g_ents.append(E)
	# 子实体先于父实体的 start 生成：start 里可以直接用具名子实体
	for k in d.get("kids", []):
		var c = spawn_ent(k["type"], null, E, k)
		if k.has("name"):
			E.refs[k["name"]] = c
	_init_anims(E)
	if DIM == "3d":
		_apply_transform(E)
	if E.handlers.has("start"):
		E.handlers["start"].call(E, 0.0)
	if d.has("audio"):
		_play_path(d["audio"]["path"], 0.7, d["audio"].get("loop", false))
	return E

func sweep_dead() -> void:
	_kill_orphans()
	var any = false
	for e in g_ents:
		if e.dead:
			any = true
			if e.alive:
				e.alive = false
				if e.obj != null:
					e.obj.queue_free()
					e.obj = null
	if any:
		var keep = []
		var ids = {}
		for e in g_ents:
			if not e.dead:
				keep.append(e)
				ids[e.id] = true
		g_ents = keep
		for k in g_contacts.keys():
			var parts = k.split("|")
			if not ids.has(int(parts[0])) or not ids.has(int(parts[1])):
				g_contacts.erase(k)

func end_game(result, msg) -> void:
	if g_over:
		return
	g_over = true
	g_result = result
	g_msg = msg
	if over_panel != null:
		over_title.text = "胜利" if result == "win" else "失败"
		over_msg.text = rj_str(msg)
		over_panel.visible = true

func restart_game() -> void:
	for e in g_ents:
		e.dead = true
	sweep_dead()
	g_contacts.clear()
	g_over = false
	g_result = ""
	g_msg = ""
	g_time = 0.0
	g_paused = false
	W.fill(false)
	# 每次重开都取初值的副本：向量状态被改分量后不会污染下一局
	var fresh = INIT_S.duplicate(true)
	for k in fresh:
		S[k] = fresh[k]
	if over_panel != null:
		over_panel.visible = false
	for inst in INITIAL:
		spawn_ent(inst["type"], _inst_at(inst))

# ===== 步进（与 Web 支持库同序）=====
func tick(dt) -> void:
	g_time += dt
	var ents = g_ents
	var i = 0
	while i < ents.size():
		var e = ents[i]
		i += 1
		if not e.alive:
			continue
		var h = e.handlers
		if h.has("input"):
			for ih in h["input"]:
				if rj_in_pressed(ih[0]):
					ih[1].call(e, dt)
		if h.has("update"):
			h["update"].call(e, dt)
		if h.has("timer"):
			for tm in h["timer"]:
				tm["t"] += dt
				if tm["t"] >= tm["interval"]:
					tm["t"] = 0.0
					tm["fn"].call(e, dt)
		if e.rot_vel != null:
			if DIM == "3d":
				e.rot["x"] += e.rot_vel["x"] * dt
				e.rot["y"] += e.rot_vel["y"] * dt
			e.rot["z"] += e.rot_vel["z"] * dt
		_step_anims(e, dt)
	if DIM == "3d":
		_step_physics_3d(dt)
	else:
		_step_physics_2d(dt)
	sweep_dead()
	whens_tick()
	if DIM == "3d":
		_follow_camera(dt)
		for e in g_ents:
			_apply_transform(e)

func _fire(a, b, dt) -> void:
	var hs = a.handlers
	if hs.has("collide"):
		for f in hs["collide"]:
			_run_filtered(a, b, dt, f)
	if b.col != null and b.trigger and hs.has("trigger"):
		for f in hs["trigger"]:
			_run_filtered(a, b, dt, f)

func _run_filtered(a, b, dt, f) -> void:
	if a.dead or b.dead:
		return
	if f[1] != "" and b.type != f[1]:
		return
	f[0].call(a, dt, b)

func _contacts(dt, three_d: bool) -> void:
	var ents = g_ents
	var i = 0
	while i < ents.size():
		var a = ents[i]
		if a.alive and a.col != null:
			var j = i + 1
			while j < ents.size():
				var b = ents[j]
				if b.alive and b.col != null and not _same_tree(a, b):
					var key = str(a.id) + "|" + str(b.id)
					var hit = _overlap3(a, b) if three_d else _overlap2(a, b)
					var was = g_contacts.has(key)
					if hit and not was:
						g_contacts[key] = true
						_fire(a, b, dt)
						_fire(b, a, dt)
					elif not hit and was:
						g_contacts.erase(key)
				j += 1
		i += 1

func _overlap3(a, b) -> bool:
	return abs(a.pos["x"] - b.pos["x"]) < a.col["x"] + b.col["x"] and abs(a.pos["y"] - b.pos["y"]) < a.col["y"] + b.col["y"] and abs(a.pos["z"] - b.pos["z"]) < a.col["z"] + b.col["z"]

func _overlap2(a, b) -> bool:
	return abs(a.pos["x"] - b.pos["x"]) < a.col["x"] + b.col["x"] and abs(a.pos["y"] - b.pos["y"]) < a.col["y"] + b.col["y"]

func _blocks(e, o) -> bool:
	return o != e and o.alive and o.col != null and not o.trigger and not e.trigger and not _same_tree(e, o)

func _resolve_axis(e, o, ax, dir) -> void:
	var pen = e.col[ax] + o.col[ax] - abs(e.pos[ax] - o.pos[ax])
	if pen > 0.0:
		e.pos[ax] -= pen * dir

func _step_physics_3d(dt) -> void:
	var ents = g_ents
	for e in ents:
		if not e.alive:
			continue
		e.grounded = false
		# 挂接中的实体由父实体带着走，不做物理积分
		if e.parent != null:
			e.vel["x"] = 0.0
			e.vel["y"] = 0.0
			e.vel["z"] = 0.0
			e.mv["x"] = 0.0
			e.mv["y"] = 0.0
			e.mv["z"] = 0.0
			continue
		if e.rb != null and not e.rb.get("kinematic", false):
			e.vel["y"] -= GRAVITY * e.rb.get("gravity", 1.0) * dt
		var vx = e.vel["x"] + e.mv["x"]
		var vy = e.vel["y"] + e.mv["y"]
		var vz = e.vel["z"] + e.mv["z"]
		if e.col != null:
			e.pos["x"] += vx * dt
			for o in ents:
				if _blocks(e, o) and _overlap3(e, o):
					_resolve_axis(e, o, "x", 1.0 if vx >= 0.0 else -1.0)
			e.pos["z"] += vz * dt
			for o in ents:
				if _blocks(e, o) and _overlap3(e, o):
					_resolve_axis(e, o, "z", 1.0 if vz >= 0.0 else -1.0)
			e.pos["y"] += vy * dt
			for o in ents:
				if _blocks(e, o) and _overlap3(e, o):
					if vy <= 0.0 and e.pos["y"] >= o.pos["y"]:
						var pen = e.col["y"] + o.col["y"] - abs(e.pos["y"] - o.pos["y"])
						e.pos["y"] += pen
						e.vel["y"] = 0.0
						e.grounded = true
					else:
						_resolve_axis(e, o, "y", 1.0 if vy >= 0.0 else -1.0)
						if vy > 0.0:
							e.vel["y"] = min(e.vel["y"], 0.0)
		else:
			e.pos["x"] += vx * dt
			e.pos["y"] += vy * dt
			e.pos["z"] += vz * dt
		e.mv["x"] = 0.0
		e.mv["y"] = 0.0
		e.mv["z"] = 0.0
		if e.pos["y"] < -80.0:
			e.dead = true
	_sync_tree()
	_contacts(dt, true)

# 2D：无重力，xy 平面
func _step_physics_2d(dt) -> void:
	var ents = g_ents
	for e in ents:
		if not e.alive:
			continue
		if e.parent != null:
			e.vel["x"] = 0.0
			e.vel["y"] = 0.0
			e.mv["x"] = 0.0
			e.mv["y"] = 0.0
			continue
		e.pos["x"] += (e.vel["x"] + e.mv["x"]) * dt
		e.pos["y"] += (e.vel["y"] + e.mv["y"]) * dt
		var damp = exp(-4.0 * dt)
		e.vel["x"] *= damp
		e.vel["y"] *= damp
		if e.col != null:
			for o in ents:
				if not _blocks(e, o) or not _overlap2(e, o):
					continue
				var px = e.col["x"] + o.col["x"] - abs(e.pos["x"] - o.pos["x"])
				var py = e.col["y"] + o.col["y"] - abs(e.pos["y"] - o.pos["y"])
				if px < py:
					e.pos["x"] += px * (1.0 if e.pos["x"] >= o.pos["x"] else -1.0)
				else:
					e.pos["y"] += py * (1.0 if e.pos["y"] >= o.pos["y"] else -1.0)
		e.mv["x"] = 0.0
		e.mv["y"] = 0.0
	_sync_tree()
	_contacts(dt, false)

func _process(delta) -> void:
	var dt = min(delta, 0.05)
	if not g_paused and not g_over:
		tick(dt)
	_tick_ui()
	if canvas != null:
		canvas.queue_redraw()
	_after_frame()

# ===== 3D 场景 =====
func _v3(a) -> Vector3:
	return Vector3(a[0], a[1], a[2])

func _look(node, from: Vector3, to: Vector3) -> void:
	var dir = to - from
	if dir.length() < 0.000001:
		node.position = from
		return
	var up = Vector3.UP if abs(dir.x) > 0.000001 or abs(dir.z) > 0.000001 else Vector3.FORWARD
	node.look_at_from_position(from, to, up)

func _build_world_3d() -> void:
	world = Node3D.new()
	add_child(world)
	var env = Environment.new()
	env.background_mode = Environment.BG_COLOR
	env.background_color = Color(SKY["color"])
	env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	env.ambient_light_energy = 0.0
	if SKY.get("fog", 0.0) > 0.0:
		env.fog_enabled = true
		env.fog_light_color = Color(SKY["color"])
		env.set("fog_mode", 1)
		env.set("fog_depth_begin", SKY["fog"] * 0.5)
		env.set("fog_depth_end", SKY["fog"])
	for l in LIGHTS:
		if l["kind"] == "ambient":
			env.ambient_light_color = Color(l["color"])
			env.ambient_light_energy = l["intensity"]
		elif l["kind"] == "sun":
			var sun = DirectionalLight3D.new()
			sun.light_color = Color(l["color"])
			sun.light_energy = l["intensity"]
			sun.shadow_enabled = l.get("shadow", false)
			world.add_child(sun)
			_look(sun, _v3(l["dir"]), Vector3.ZERO)
		elif l["kind"] == "point":
			var lamp = OmniLight3D.new()
			lamp.light_color = Color(l["color"])
			lamp.light_energy = l["intensity"]
			lamp.omni_range = l["range"]
			world.add_child(lamp)
			lamp.position = _v3(l["at"])
	var we = WorldEnvironment.new()
	we.environment = env
	world.add_child(we)
	camera = Camera3D.new()
	camera.near = 0.1
	camera.far = 500.0
	camera.fov = 60.0
	world.add_child(camera)
	if CAM.get("mode", "fixed") == "fixed":
		var fov = CAM.get("fov", 60.0)
		camera.fov = fov if fov > 0.0 else 60.0
		_look(camera, _v3(CAM.get("at", [0.0, 8.0, 12.0])), _v3(CAM.get("look", [0.0, 0.0, 0.0])))
	camera.make_current()

func _first_alive(type):
	for e in g_ents:
		if e.alive and e.type == type:
			return e
	for e in g_ents:
		if e.alive:
			return e
	return null

func _follow_camera(dt) -> void:
	if CAM.get("mode", "fixed") != "follow" or camera == null:
		return
	var t = _first_alive(CAM["target"])
	if t == null:
		return
	var rate = CAM.get("lerp", 8.0)
	var k = 1.0 - exp(-(rate if rate != 0.0 else 8.0) * dt) if cam_init else 1.0
	cam_init = true
	cam_pos["x"] += (t.pos["x"] - cam_pos["x"]) * k
	cam_pos["y"] += (t.pos["y"] + CAM["height"] - cam_pos["y"]) * k
	cam_pos["z"] += (t.pos["z"] + CAM["distance"] - cam_pos["z"]) * k
	_look(camera, Vector3(cam_pos["x"], cam_pos["y"], cam_pos["z"]), Vector3(t.pos["x"], t.pos["y"] + 1.0, t.pos["z"]))

func _texture(path):
	var full = "res://" + rj_str(path)
	return load(full) if ResourceLoader.exists(full) else null

func _make_material(m):
	var mat = StandardMaterial3D.new()
	if m == null:
		mat.albedo_color = Color("#8fa4c8")
		return mat
	mat.albedo_color = Color(m.get("color", "#ffffff"))
	mat.metallic = m.get("metallic", 0.0)
	mat.roughness = m.get("roughness", 0.8)
	if m.get("emission", 0.0) != 0.0:
		mat.emission_enabled = true
		mat.emission = Color(m.get("emissiveColor", m.get("color", "#ffffff")))
		mat.emission_energy_multiplier = m["emission"]
	if m.get("opacity", 1.0) < 1.0:
		mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
		mat.albedo_color.a = m["opacity"]
	if m.has("texture"):
		var tex = _texture(m["texture"])
		if tex != null:
			mat.albedo_texture = tex
	return mat

func _build_mesh(d):
	var node = Node3D.new()
	node.rotation_order = EULER_ORDER_XYZ
	if d.has("mesh"):
		var spec = d["mesh"]
		var p = spec.get("p", {})
		var shape = spec["shape"]
		var mesh = null
		match shape:
			"box":
				mesh = BoxMesh.new()
				mesh.size = Vector3(p.get("width", 1.0), p.get("height", 1.0), p.get("depth", 1.0))
			"sphere":
				mesh = SphereMesh.new()
				mesh.radius = p.get("radius", 0.5)
				mesh.height = p.get("radius", 0.5) * 2.0
			"capsule":
				mesh = CapsuleMesh.new()
				mesh.radius = p.get("radius", 0.5)
				mesh.height = max(p.get("height", 1.8), p.get("radius", 0.5) * 2.0)
			"cylinder":
				mesh = CylinderMesh.new()
				mesh.top_radius = p.get("radiusTop", p.get("radius", 0.5))
				mesh.bottom_radius = p.get("radiusBottom", p.get("radius", 0.5))
				mesh.height = p.get("height", 1.0)
			"plane":
				mesh = PlaneMesh.new()
				mesh.size = Vector2(p.get("width", 10.0), p.get("height", 10.0))
			"cone":
				mesh = CylinderMesh.new()
				mesh.top_radius = 0.0
				mesh.bottom_radius = p.get("radius", 0.5)
				mesh.height = p.get("height", 1.0)
			"torus":
				mesh = TorusMesh.new()
				mesh.inner_radius = max(0.001, p.get("radius", 0.5) - p.get("tube", 0.15))
				mesh.outer_radius = p.get("radius", 0.5) + p.get("tube", 0.15)
			"sprite":
				var tex = _texture(p.get("path", ""))
				if tex != null:
					var sprite = Sprite3D.new()
					sprite.texture = tex
					sprite.billboard = BaseMaterial3D.BILLBOARD_ENABLED
					sprite.pixel_size = p.get("size", 1.0) / max(1.0, float(tex.get_width()))
					node.add_child(sprite)
			"model":
				var scene = _texture(p.get("path", ""))
				if scene is PackedScene:
					node.add_child(scene.instantiate())
		if mesh != null:
			var mi = MeshInstance3D.new()
			mi.mesh = mesh
			mi.material_override = _make_material(MATS.get(spec.get("mat", ""), null))
			node.set_meta("mat", mi.material_override)
			if shape == "plane":
				mi.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
			if shape == "torus":
				mi.rotation.x = PI / 2.0
			node.add_child(mi)
	world.add_child(node)
	return node

func _apply_transform(E) -> void:
	if E.obj == null:
		return
	E.obj.position = Vector3(E.pos["x"], E.pos["y"], E.pos["z"])
	E.obj.rotation = Vector3(E.we["x"], E.we["y"], E.we["z"])
	E.obj.scale = Vector3(E.ws["x"], E.ws["y"], E.ws["z"])
	if E.tint != E.tint_on:
		E.tint_on = E.tint
		var mat = E.obj.get_meta("mat", null)
		if E.tint != null and mat != null:
			var tinted = Color(E.tint)
			tinted.a = mat.albedo_color.a
			mat.albedo_color = tinted

# ===== 2D 绘制 =====
func _build_world_2d() -> void:
	canvas = RjCanvas.new()
	canvas.host = self
	add_child(canvas)

func draw_2d(c) -> void:
	var size = get_viewport().get_visible_rect().size
	var unit = min(size.x / 2.0 / EXT["w"], size.y / 2.0 / EXT["h"])
	c.draw_set_transform(Vector2.ZERO, 0.0, Vector2.ONE)
	c.draw_rect(Rect2(Vector2.ZERO, size), Color(SKY.get("color", "#10131a")))
	for e in g_ents:
		if not e.alive or e.draw == null:
			continue
		var m = MATS.get(e.draw.get("mat", ""), null)
		var color = Color(m.get("color", "#8fa4c8")) if m != null else Color("#8fa4c8")
		if e.tint != null:
			color = Color(e.tint)
		if m != null and m.get("opacity", 1.0) < 1.0:
			color.a = m["opacity"]
		var p = e.draw.get("p", {})
		c.draw_set_transform(Vector2(size.x / 2.0 + e.pos["x"] * unit, size.y / 2.0 - e.pos["y"] * unit), -e.we["z"], Vector2.ONE)
		if e.draw["shape"] == "sphere":
			# 圆按 x 方向的缩放放大，与碰撞盒一致
			c.draw_circle(Vector2.ZERO, p.get("radius", 0.5) * e.ws["x"] * unit, color)
		elif e.draw["shape"] == "sprite":
			if e.tex == null:
				e.tex = _texture(p.get("path", ""))
			if e.tex != null:
				var sw = p.get("size", 1.0) * e.ws["x"] * unit
				var sh = p.get("size", 1.0) * e.ws["y"] * unit
				c.draw_texture_rect(e.tex, Rect2(-sw / 2.0, -sh / 2.0, sw, sh), false)
		else:
			var w = p.get("width", p.get("radius", 0.5) * 2.0) * e.ws["x"] * unit
			var h = p.get("height", p.get("radius", 0.5) * 2.0) * e.ws["y"] * unit
			c.draw_rect(Rect2(-w / 2.0, -h / 2.0, w, h), color)
	c.draw_set_transform(Vector2.ZERO, 0.0, Vector2.ONE)

# ===== UI 覆盖层 =====
func _anchor(c, at, margin = 12) -> void:
	var anchor = at if typeof(at) == TYPE_STRING else "center"
	var presets = {
		"topLeft": Control.PRESET_TOP_LEFT, "top": Control.PRESET_CENTER_TOP, "topRight": Control.PRESET_TOP_RIGHT,
		"left": Control.PRESET_CENTER_LEFT, "center": Control.PRESET_CENTER, "right": Control.PRESET_CENTER_RIGHT,
		"bottomLeft": Control.PRESET_BOTTOM_LEFT, "bottom": Control.PRESET_CENTER_BOTTOM, "bottomRight": Control.PRESET_BOTTOM_RIGHT,
	}
	var low = anchor.to_lower()
	c.grow_horizontal = Control.GROW_DIRECTION_END if low.ends_with("left") else (Control.GROW_DIRECTION_BEGIN if low.ends_with("right") else Control.GROW_DIRECTION_BOTH)
	c.grow_vertical = Control.GROW_DIRECTION_END if low.begins_with("top") else (Control.GROW_DIRECTION_BEGIN if low.begins_with("bottom") else Control.GROW_DIRECTION_BOTH)
	c.set_anchors_and_offsets_preset(presets.get(anchor, Control.PRESET_TOP_LEFT), Control.PRESET_MODE_MINSIZE, margin)

func _build_ui() -> void:
	var layer = CanvasLayer.new()
	add_child(layer)
	ui_root = Control.new()
	ui_root.mouse_filter = Control.MOUSE_FILTER_IGNORE
	layer.add_child(ui_root)
	ui_root.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	for item in UIS:
		if item["k"] == "text":
			var label = Label.new()
			label.add_theme_font_size_override("font_size", int(item["size"]))
			label.add_theme_color_override("font_color", Color(item["color"]))
			label.mouse_filter = Control.MOUSE_FILTER_IGNORE
			ui_root.add_child(label)
			_anchor(label, item["at"])
			item["node"] = label
		elif item["k"] == "button":
			var button = Button.new()
			button.text = item["text"]
			button.custom_minimum_size = Vector2(44, 44)
			button.focus_mode = Control.FOCUS_NONE
			button.pressed.connect(item["on"])
			ui_root.add_child(button)
			_anchor(button, item["at"])
		elif item["k"] == "bar":
			var bar = ProgressBar.new()
			bar.min_value = 0.0
			bar.max_value = 1.0
			bar.step = 0.0
			bar.show_percentage = false
			bar.custom_minimum_size = Vector2(item["width"], 12)
			bar.modulate = Color(item["color"])
			bar.mouse_filter = Control.MOUSE_FILTER_IGNORE
			ui_root.add_child(bar)
			_anchor(bar, item["at"])
			item["node"] = bar
	over_panel = ColorRect.new()
	over_panel.color = Color(0.04, 0.055, 0.094, 0.72)
	over_panel.visible = false
	ui_root.add_child(over_panel)
	over_panel.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	var box = VBoxContainer.new()
	box.alignment = BoxContainer.ALIGNMENT_CENTER
	over_panel.add_child(box)
	box.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	over_title = Label.new()
	over_title.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	over_title.add_theme_font_size_override("font_size", 42)
	box.add_child(over_title)
	over_msg = Label.new()
	over_msg.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	box.add_child(over_msg)
	var again = Button.new()
	again.text = "再来一局"
	again.custom_minimum_size = Vector2(160, 48)
	again.size_flags_horizontal = Control.SIZE_SHRINK_CENTER
	again.focus_mode = Control.FOCUS_NONE
	again.pressed.connect(restart_game)
	box.add_child(again)
	if DisplayServer.is_touchscreen_available():
		_build_touch_controls()

func _build_touch_controls() -> void:
	var ring = Panel.new()
	var style = StyleBoxFlat.new()
	style.bg_color = Color(1, 1, 1, 0.12)
	style.set_corner_radius_all(60)
	ring.add_theme_stylebox_override("panel", style)
	ring.custom_minimum_size = Vector2(120, 120)
	ring.mouse_filter = Control.MOUSE_FILTER_IGNORE
	ui_root.add_child(ring)
	_anchor(ring, "bottomLeft", 24)
	var offset = 24
	for key in PADS:
		var pad = Button.new()
		pad.text = "跳" if key == "jump" else "用"
		pad.custom_minimum_size = Vector2(64, 64)
		pad.focus_mode = Control.FOCUS_NONE
		pad.button_down.connect(_pad_down.bind(key))
		pad.button_up.connect(_pad_up.bind(key))
		ui_root.add_child(pad)
		_anchor(pad, "bottomRight", offset)
		offset += 76

func _pad_down(key) -> void:
	in_pressed[key] = true
	in_pad[key] = true

func _pad_up(key) -> void:
	in_pad.erase(key)

func _tick_ui() -> void:
	for item in UIS:
		if not item.has("node"):
			continue
		if item["k"] == "text":
			item["node"].text = rj_str(item["get"].call())
		elif item["k"] == "bar":
			var v = item["get"].call()
			item["node"].value = rj_clamp(v if v != null else 0.0, 0.0, 1.0)

# ===== 音频 =====
func _play_path(path, volume, loop) -> void:
	var stream = _texture(path)
	if not (stream is AudioStream):
		return
	var player = AudioStreamPlayer.new()
	player.stream = stream
	player.volume_db = linear_to_db(max(0.0001, rj_clamp(volume if volume != null else 1.0, 0.0, 1.0)))
	add_child(player)
	if loop:
		player.finished.connect(player.play)
	else:
		player.finished.connect(player.queue_free)
	player.play()

func rj_play_audio(key) -> void:
	if AUDIOS.has(key):
		var a = AUDIOS[key]
		_play_path(a["path"], a.get("volume", 1.0), a.get("loop", false))

# ===== 确定性轨迹（跨引擎一致性验证）=====
# 固定步长 + 脚本化逻辑输入 + 固定随机种子，逐帧输出逻辑状态；与 Web 的 __ruojingTrace 同一协议。
func _plain(v):
	if typeof(v) == TYPE_FLOAT:
		return null if is_nan(v) or is_inf(v) else v
	if v is RjEntity:
		return "#" + str(v.id)
	if typeof(v) == TYPE_DICTIONARY:
		if v.has("x"):
			return [_plain(v["x"]), _plain(v["y"]), _plain(v["z"])] if v.has("z") else [_plain(v["x"]), _plain(v["y"])]
		return _plain_map(v)
	return v

# 状态表/属性表按键展开：名为 x 的状态不能被当成向量
func _plain_map(m):
	var out = {}
	for k in m:
		out[k] = _plain(m[k])
	return out

func _snapshot():
	var list = []
	for e in g_ents:
		if e.alive:
			var item = {
				"id": e.id, "type": e.type, "p": _plain(e.pos),
				"r": _plain(e.rot), "yaw": _plain(e.yaw), "s": _plain(e.scl), "g": e.grounded, "props": _plain_map(e.props),
			}
			if e.tint != null:
				item["c"] = e.tint
			if e.parent != null:
				item["par"] = e.parent.id
				item["o"] = _plain(e.off)
			list.append(item)
	return {"t": _plain(g_time), "phase": "over" if g_over else "playing", "result": g_result, "msg": g_msg, "S": _plain_map(S), "E": list}

func run_trace(script):
	tracing = true
	rj_set_seed(script.get("seed", 1))
	_reset_input()
	g_seq = 0
	restart_game()
	var dt = 1.0 / float(script.get("hz", 60))
	var frames = []
	for step in script.get("steps", []):
		var mv = step.get("move")
		in_joy = {"x": float(mv[0]), "y": float(mv[1])} if mv != null else null
		var ptr = step.get("pointer")
		if ptr != null:
			in_ptr = {"x": float(ptr[0]), "y": float(ptr[1])}
		in_pad = {}
		for n in step.get("down", []):
			in_pad[n] = true
		if step.get("restart", false):
			restart_game()
		for k in range(int(step.get("frames", 1))):
			if k == 0:
				for n in step.get("press", []):
					in_pressed[n] = true
				if step.get("tap", false):
					in_tap = true
			if not g_paused and not g_over:
				tick(dt)
			_after_frame()
			frames.append(_snapshot())
	_reset_input()
	rj_set_seed(null)
	tracing = false
	return {"runtime": "dsl-godot", "frames": frames}

func _run_trace_file(path: String, out_path: String) -> void:
	var script = JSON.parse_string(FileAccess.get_file_as_string(path))
	if typeof(script) != TYPE_DICTIONARY:
		push_error("轨迹脚本不是 JSON 对象：" + path)
		get_tree().quit(2)
		return
	var text = JSON.stringify(run_trace(script), "", false, true)
	if out_path == "":
		print(text)
	else:
		var file = FileAccess.open(out_path, FileAccess.WRITE)
		if file == null:
			push_error("无法写入轨迹输出：" + out_path)
			get_tree().quit(2)
			return
		file.store_string(text)
		file.close()
	get_tree().quit(0)
`;

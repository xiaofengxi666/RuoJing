extends SceneTree
## Run the configured main scene and observe it through the same viewport that receives player input.
## Optional visual capture: when RUOJING_GODOT_CAPTURE_DIR is set and a real rendering viewport is
## active (non-headless), captures PNG frames and prints RUOJING_GODOT_CAPTURES=<json>. In headless
## mode it prints RUOJING_GODOT_CAPTURE_UNAVAILABLE:headless without fabricating images.

var _capture_dir := ""
var _captures: Array[Dictionary] = []
var _capture_warned := false
var _record_dir := ""
var _origin_frame := 0
var _recorded: Array[Dictionary] = []
var _step_times: Array[Dictionary] = []
var _capped := false
var _route_check := {"passed": 0, "total": 0}
var _logic_steps: Array[Dictionary] = []

func _logic_value(value: Variant) -> bool:
	if value is String:
		return value.length() <= 96
	if value is float:
		return is_finite(value)
	return value is bool or (value is int and abs(value) <= 9007199254740991)

func _logic_start(expect: Dictionary) -> Dictionary:
	var node_path := NodePath(expect.get("node", "."))
	var target := current_scene.get_node_or_null(node_path) if current_scene else null
	if not target or not (expect.property in target):
		return {}
	var before: Variant = target.get(expect.property)
	if not _logic_value(before):
		return {}
	return {"instance": target.get_instance_id(), "node": str(node_path), "property": expect.property,
		"before": before, "start_frame": Engine.get_process_frames()}

func _elapsed_ms() -> int:
	return roundi((Engine.get_process_frames() - _origin_frame) * 1000.0 / 60.0)

func _record_draw() -> void:
	var elapsed := _elapsed_ms()
	if elapsed >= 20000 or _recorded.size() >= 200:
		_capped = true
		return
	if not _recorded.is_empty() and elapsed - int(_recorded[-1].elapsed_ms) < 99:
		return
	var texture := root.get_texture()
	if not texture:
		return
	var img := texture.get_image()
	if not img or img.is_empty():
		return
	var scale_factor := minf(1, 640.0 / maxf(img.get_width(), img.get_height()))
	if scale_factor < 1:
		img.resize(maxi(1, roundi(img.get_width() * scale_factor)), maxi(1, roundi(img.get_height() * scale_factor)), Image.INTERPOLATE_BILINEAR)
	var filename := "rec-%03d.jpg" % _recorded.size()
	if img.save_jpg(_record_dir.path_join(filename), 0.85) == OK:
		_recorded.append({"file": filename, "elapsed_ms": elapsed, "step_index": _step_times.size() - 1})

func _finish_recording() -> void:
	if _record_dir.is_empty():
		return
	RenderingServer.frame_post_draw.disconnect(_record_draw)
	if not _step_times.is_empty():
		_step_times[-1].end_ms = _elapsed_ms()
	var manifest := FileAccess.open(_record_dir.path_join("recording.json"), FileAccess.WRITE)
	if manifest:
		manifest.store_string(JSON.stringify({"frames": _recorded, "steps": _step_times, "truncated": _capped}))
		manifest.close()
	_record_dir = ""

## Sample the imported instance while the input is held. A running clock alone
## cannot distinguish an animated mesh from a clip with frozen bone poses.
class ModelProbe:
	const AXES := {"+X": Vector3.RIGHT, "-X": Vector3.LEFT, "+Z": Vector3.BACK, "-Z": Vector3.FORWARD}
	const MIN_FORWARD_DOT := 0.70710678 # A forward step allows up to 45 degrees of yaw error.
	var model: Node3D
	var player: AnimationPlayer
	var skeleton: Skeleton3D
	var clip := ""
	var previous_time := -1.0
	var previous_pose: Array[Transform3D] = []
	var changed_frames := 0
	var check_facing: bool
	var forward_axis := ""
	var previous_position: Vector3
	var moving_frames := 0
	var min_dot := 1.0
	var record: Dictionary

	func _init(scene: Node, slot_id: String, slot: Dictionary, step: int, requested_clip: String,
			forward_motion: bool, catalog_axes: Dictionary) -> void:
		clip = requested_clip
		check_facing = forward_motion
		var target := str(slot.get("target", ""))
		record = {"slot": slot_id, "step": step, "target": target, "node": slot.get("node", ""), "clip": clip, "ok": false}
		var path := "res://" + target
		model = scene.get_node_or_null(NodePath(str(slot.get("node", "")))) as Node3D
		if not model or model.scene_file_path != path or not target.ends_with(".glb"):
			record.reason = "槽位未实例化指定 GLB：" + target
			return
		record.sha256 = FileAccess.get_sha256(path)
		if str(record.sha256).is_empty():
			record.reason = "无法读取槽位模型字节"
			return
		if check_facing:
			var reviewed: Variant = slot.get("forward_axes", {})
			if not reviewed is Dictionary:
				record.reason = "forward_axes 需要按 GLB SHA-256 登记正面轴"
				return
			forward_axis = str(catalog_axes.get(record.sha256, reviewed.get(record.sha256, "")))
			previous_position = model.global_position
		var meshes := model.find_children("*", "MeshInstance3D", true, false)
		if model is MeshInstance3D:
			meshes.append(model)
		for node in meshes:
			var mesh := node as MeshInstance3D
			if not mesh.is_visible_in_tree() or not mesh.mesh or mesh.mesh.get_surface_count() == 0:
				continue
			if clip.is_empty():
				record.ok = true
				return
			if mesh.skin and not mesh.skeleton.is_empty():
				skeleton = mesh.get_node_or_null(mesh.skeleton) as Skeleton3D
				if skeleton and skeleton.get_bone_count() > 0:
					break
		if clip.is_empty() or not skeleton:
			record.reason = "未找到可见网格或其绑定的骨骼"
			return
		for node in model.find_children("*", "AnimationPlayer", true, false):
			if node.has_animation(clip):
				player = node
				break
		record.reason = "移动时骨骼动画未推进：" + clip if player else "缺少动作：" + clip

	func sample() -> void:
		if check_facing and is_instance_valid(model):
			var movement := model.global_position - previous_position
			previous_position = model.global_position
			movement.y = 0
			if movement.length_squared() > 1e-10:
				moving_frames += 1
				if AXES.has(forward_axis):
					var facing: Vector3 = model.global_transform.basis * AXES[forward_axis]
					facing.y = 0
					min_dot = minf(min_dot, facing.normalized().dot(movement.normalized()))
		if not is_instance_valid(player) or not is_instance_valid(skeleton) or player.current_animation != clip:
			previous_time = -1.0
			previous_pose.clear()
			return
		var time := player.current_animation_position
		var pose: Array[Transform3D] = []
		var changed := false
		for bone in range(skeleton.get_bone_count()):
			var transform := skeleton.get_bone_pose(bone)
			if bone < previous_pose.size() and not transform.is_equal_approx(previous_pose[bone]):
				changed = true
			pose.append(transform)
		if previous_time >= 0.0 and not is_equal_approx(previous_time, time) and changed:
			changed_frames += 1
		previous_time = time
		previous_pose = pose

	func finish() -> Dictionary:
		if not clip.is_empty():
			record.changed_frames = changed_frames
			if changed_frames >= 2 and is_instance_valid(model) and model.is_visible_in_tree():
				record.ok = true
				record.erase("reason")
		if check_facing and record.has("sha256"):
			var reason := ""
			if not AXES.has(forward_axis):
				reason = "当前 GLB 的正面轴未经核验。可用 review_model(check_orientation=true) 审查，或按哈希在槽位的 forward_axes 中登记实拍结果。"
			elif not is_instance_valid(model) or not model.is_visible_in_tree():
				reason = "行走步骤结束时模型不可见"
			elif moving_frames == 0:
				reason = "向前行走步骤未观测到水平位移"
			elif min_dot < MIN_FORWARD_DOT:
				reason = "模型正面与移动方向不符（最小点积 %.3f）" % min_dot
			record.facing = {"forward_axis": forward_axis if AXES.has(forward_axis) else null,
				"moving_frames": moving_frames, "min_dot": min_dot if AXES.has(forward_axis) and moving_frames > 0 else null,
				"ok": reason.is_empty()}
			if record.ok and not reason.is_empty():
				record.ok = false
				record.reason = reason
		return record

func _initialize() -> void:
	_capture_dir = OS.get_environment("RUOJING_GODOT_CAPTURE_DIR").strip_edges()
	call_deferred("_run")

func _fail(reason: String) -> void:
	_route_check["reason"] = reason
	print("RUOJING_ROUTE_CHECK=" + JSON.stringify(_route_check))
	_finish_recording()
	if not _captures.is_empty():
		print("RUOJING_GODOT_CAPTURES=" + JSON.stringify(_captures))
	push_error("若境试玩：" + reason)
	quit(1)

func _run() -> void:
	var plan = JSON.parse_string(FileAccess.get_file_as_string("res://ruojing-playtest.json"))
	if not plan is Dictionary or not plan.get("steps") is Array or plan.steps.is_empty() or plan.steps.size() > 64:
		_fail("ruojing-playtest.json 需要 1 至 64 个 steps")
		return
	_route_check.total = plan.steps.size()
	var logic_file := OS.get_environment("RUOJING_GODOT_LOGIC_FILE")
	var main_scene: String = ProjectSettings.get_setting("application/run/main_scene", "")
	if main_scene.is_empty() or change_scene_to_file(main_scene) != OK:
		_fail("无法加载工程主场景 " + main_scene)
		return
	await scene_changed
	if DisplayServer.get_name() != "headless" and not OS.get_environment("RUOJING_GODOT_RECORD_DIR").is_empty():
		_record_dir = OS.get_environment("RUOJING_GODOT_RECORD_DIR")
		_origin_frame = Engine.get_process_frames()
		RenderingServer.frame_post_draw.connect(_record_draw)
	var catalog_axes: Dictionary = {}
	var axes_file := OS.get_environment("RUOJING_GODOT_FORWARD_AXES")
	if not axes_file.is_empty():
		var parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string(axes_file))
		if parsed is Dictionary:
			catalog_axes = parsed
	var has_explicit_capture := false
	for s in plan.steps:
		if s is Dictionary and s.has("capture"):
			has_explicit_capture = true
			break
	if not _capture_dir.is_empty() and not has_explicit_capture:
		await _capture_frame("step-00-initial.png", "initial", 0)
	for index in range(plan.steps.size()):
		var step = plan.steps[index]
		_route_check["failed_step"] = index + 1
		var label := "步骤 %d" % (index + 1)
		if not step is Dictionary or not step.get("expect") is Dictionary:
			_fail(label + " 需要 expect 状态断言")
			return
		var expect: Dictionary = step.expect
		if not _record_dir.is_empty():
			if not _step_times.is_empty():
				_step_times[-1].end_ms = _elapsed_ms()
			_step_times.append({"index": index, "label": str(step.get("capture", label)), "start_ms": _elapsed_ms(),
				"input": step.has("key") or step.has("click")})
		if not expect.get("property") is String or expect.property.is_empty() or not expect.has("equals"):
			_fail(label + " 的 expect 需要 property 和 equals")
			return
		if not expect.get("node", ".") is String:
			_fail(label + " 的 node 需要场景节点路径")
			return
		var probe: ModelProbe
		if step.has("expect_forward_motion") and (not step.expect_forward_motion is bool or not step.has("model_slot")):
			_fail(label + " 的 expect_forward_motion 需要布尔值和 model_slot")
			return
		if step.has("model_slot"):
			var slots = plan.get("model_slots", {})
			if not slots is Dictionary or not step.model_slot is String or not slots.get(step.model_slot) is Dictionary:
				_fail(label + " 引用了未定义的模型槽位")
				return
			var slot: Dictionary = slots[step.model_slot]
			label += " · " + str(slot.get("label", step.model_slot))
			probe = ModelProbe.new(current_scene, step.model_slot, slot, index + 1, str(step.get("clip", "")),
				step.get("expect_forward_motion", false), catalog_axes)
		var logic: Dictionary = {}
		if not logic_file.is_empty():
			logic = _logic_start(expect)
		if step.has("key"):
			if not step.key is String:
				_fail(label + " 的 key 需要键名")
				return
			var code := OS.find_keycode_from_string(step.key)
			if code == KEY_NONE or code == KEY_UNKNOWN:
				_fail(label + " 的键名无法识别：" + step.key)
				return
			var hold_frames := clampi(int(step.get("hold_frames", 1)), 1, 180)
			_send_key(code, true)
			for _h in range(hold_frames):
				await process_frame
				if probe:
					probe.sample()
			_send_key(code, false)
			await process_frame
			if probe and probe.check_facing:
				probe.sample()
		if step.has("click"):
			var click = step.click
			if not click is Dictionary or not (click.has("x") and click.has("y")):
				_fail(label + " 的 click 需要包含 x 和 y 坐标")
				return
			var pos := Vector2(float(click.x), float(click.y))
			_send_click(pos, true)
			await process_frame
			if probe and probe.check_facing:
				probe.sample()
			_send_click(pos, false)
			await process_frame
			if probe and probe.check_facing:
				probe.sample()
		var wait_frames := clampi(int(step.get("wait_frames", 0)), 0, 300)
		for _w in range(wait_frames):
			await process_frame
			if probe:
				probe.sample()
		if probe:
			var observation := probe.finish()
			print("RUOJING_MODEL_PROBE=" + JSON.stringify(observation))
			if not observation.ok:
				if not _capture_dir.is_empty():
					await _capture_frame("step-%02d.png" % (index + 1), label + " · 模型检查失败", index + 1)
				_fail(label + "：" + str(observation.reason))
				return
		var matched := false
		var actual: Variant = null
		for frame in range(300):
			var target := current_scene.get_node_or_null(NodePath(expect.get("node", "."))) if current_scene else null
			if target and expect.property in target:
				actual = target.get(expect.property)
				if actual == expect.equals:
					matched = true
					break
			await process_frame
		if not matched:
			if not _capture_dir.is_empty():
				await _capture_frame("step-%02d.png" % (index + 1), label + " · 状态断言失败", index + 1)
			_fail("%s 预期 %s.%s = %s，实测 %s" % [label, expect.get("node", "."), expect.property, expect.equals, actual])
			return
		print("%s 通过：%s = %s" % [label, expect.property, expect.equals])
		if not logic.is_empty() and _logic_value(actual):
			var same_node := current_scene.get_node_or_null(NodePath(logic.node)) if current_scene else null
			if same_node and same_node.get_instance_id() == logic.instance:
				logic.erase("instance")
				logic["step"] = index + 1
				logic["after"] = actual
				logic["end_frame"] = Engine.get_process_frames()
				_logic_steps.append(logic)
		_route_check.passed = index + 1
		_route_check.erase("failed_step")
		if not _capture_dir.is_empty():
			var want_capture = step.get("capture", not has_explicit_capture)
			if want_capture is String and not want_capture.is_empty():
				await _capture_frame("step-%02d.png" % (index + 1), want_capture, index + 1)
			elif want_capture == true:
				await _capture_frame("step-%02d.png" % (index + 1), "%s=%s" % [expect.property, str(expect.equals)], index + 1)
	if not _captures.is_empty():
		print("RUOJING_GODOT_CAPTURES=" + JSON.stringify(_captures))
	_finish_recording()
	if not logic_file.is_empty():
		var output := FileAccess.open(logic_file, FileAccess.WRITE)
		if output:
			output.store_string(JSON.stringify({"engine_version": Engine.get_version_info().string,
				"scene": main_scene, "steps": _logic_steps}, "", true, true))
			output.close()
	print("RUOJING_ROUTE_CHECK=" + JSON.stringify(_route_check))
	print("RUOJING_PLAYTEST_PASSED")
	quit(0)

func _capture_frame(filename: String, label: String, step_index: int) -> void:
	if DisplayServer.get_name().to_lower() == "headless":
		if not _capture_warned:
			_capture_warned = true
			print("RUOJING_GODOT_CAPTURE_UNAVAILABLE:headless")
		return
	await RenderingServer.frame_post_draw
	var viewport := get_root()
	if viewport == null or viewport.get_texture() == null:
		if not _capture_warned:
			_capture_warned = true
			print("RUOJING_GODOT_CAPTURE_UNAVAILABLE:no_viewport_texture")
		return
	var img := viewport.get_texture().get_image()
	if img == null or img.is_empty():
		if not _capture_warned:
			_capture_warned = true
			print("RUOJING_GODOT_CAPTURE_UNAVAILABLE:empty_image")
		return
	var out_path := _capture_dir.path_join(filename)
	if img.save_png(out_path) == OK:
		_captures.append({"file": filename, "label": label, "step_index": step_index})

func _send_key(code: Key, pressed: bool) -> void:
	var event := InputEventKey.new()
	event.keycode = code
	event.physical_keycode = code
	event.pressed = pressed
	Input.parse_input_event(event)
	Input.flush_buffered_events()

func _send_click(pos: Vector2, pressed: bool) -> void:
	var event := InputEventMouseButton.new()
	event.button_index = MOUSE_BUTTON_LEFT
	event.position = pos
	event.global_position = pos
	event.pressed = pressed
	Input.parse_input_event(event)
	Input.flush_buffered_events()

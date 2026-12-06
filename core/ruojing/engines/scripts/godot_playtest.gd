extends SceneTree
## Run the configured main scene and observe it through the same viewport that receives player input.
## Optional visual capture: when RUOJING_GODOT_CAPTURE_DIR is set and a real rendering viewport is
## active (non-headless), captures PNG frames and prints RUOJING_GODOT_CAPTURES=<json>. In headless
## mode it prints RUOJING_GODOT_CAPTURE_UNAVAILABLE:headless without fabricating images.

var _capture_dir := ""
var _captures: Array[Dictionary] = []
var _capture_warned := false

func _initialize() -> void:
	_capture_dir = OS.get_environment("RUOJING_GODOT_CAPTURE_DIR").strip_edges()
	call_deferred("_run")

func _fail(reason: String) -> void:
	push_error("若境试玩：" + reason)
	quit(1)

func _run() -> void:
	var plan = JSON.parse_string(FileAccess.get_file_as_string("res://ruojing-playtest.json"))
	if not plan is Dictionary or not plan.get("steps") is Array or plan.steps.is_empty() or plan.steps.size() > 64:
		_fail("ruojing-playtest.json 需要 1 至 64 个 steps")
		return
	var main_scene: String = ProjectSettings.get_setting("application/run/main_scene", "")
	if main_scene.is_empty() or change_scene_to_file(main_scene) != OK:
		_fail("无法加载工程主场景 " + main_scene)
		return
	await scene_changed
	var has_explicit_capture := false
	for s in plan.steps:
		if s is Dictionary and s.has("capture"):
			has_explicit_capture = true
			break
	if not _capture_dir.is_empty() and not has_explicit_capture:
		await _capture_frame("step-00-initial.png", "initial", 0)
	for index in range(plan.steps.size()):
		var step = plan.steps[index]
		var label := "步骤 %d" % (index + 1)
		if not step is Dictionary or not step.get("expect") is Dictionary:
			_fail(label + " 需要 expect 状态断言")
			return
		var expect: Dictionary = step.expect
		if not expect.get("property") is String or expect.property.is_empty() or not expect.has("equals"):
			_fail(label + " 的 expect 需要 property 和 equals")
			return
		if not expect.get("node", ".") is String:
			_fail(label + " 的 node 需要场景节点路径")
			return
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
			_send_key(code, false)
			await process_frame
		if step.has("click"):
			var click = step.click
			if not click is Dictionary or not (click.has("x") and click.has("y")):
				_fail(label + " 的 click 需要包含 x 和 y 坐标")
				return
			var pos := Vector2(float(click.x), float(click.y))
			_send_click(pos, true)
			await process_frame
			_send_click(pos, false)
			await process_frame
		var wait_frames := clampi(int(step.get("wait_frames", 0)), 0, 300)
		for _w in range(wait_frames):
			await process_frame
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
			_fail("%s 预期 %s.%s = %s，实测 %s" % [label, expect.get("node", "."), expect.property, expect.equals, actual])
			return
		print("%s 通过：%s = %s" % [label, expect.property, expect.equals])
		if not _capture_dir.is_empty():
			var want_capture = step.get("capture", not has_explicit_capture)
			if want_capture is String and not want_capture.is_empty():
				await _capture_frame("step-%02d.png" % (index + 1), want_capture, index + 1)
			elif want_capture == true:
				await _capture_frame("step-%02d.png" % (index + 1), "%s=%s" % [expect.property, str(expect.equals)], index + 1)
	if not _captures.is_empty():
		print("RUOJING_GODOT_CAPTURES=" + JSON.stringify(_captures))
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

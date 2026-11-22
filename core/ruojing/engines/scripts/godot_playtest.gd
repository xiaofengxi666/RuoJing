extends SceneTree
## Run the configured main scene and observe it through the same viewport that receives player input.

func _initialize() -> void:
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
			_send_key(code, true)
			await process_frame
			_send_key(code, false)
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
	print("RUOJING_PLAYTEST_PASSED")
	quit(0)

func _send_key(code: Key, pressed: bool) -> void:
	var event := InputEventKey.new()
	event.keycode = code
	event.physical_keycode = code
	event.pressed = pressed
	Input.parse_input_event(event)
	Input.flush_buffered_events()
